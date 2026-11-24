# Deploy the lab on a local server

## Prepare the cluster

- Use a Kubernetes cluster with Traefik and an IngressClass named `traefik`. For a fresh K3s lab, start K3s with `--disable=servicelb` so MetalLB assigns the load-balancer addresses. [K3s networking documentation](https://docs.k3s.io/networking/networking-services)
- Install Python 3 and a cluster-compatible `kubectl` with `kubectl wait --for=create` support. Check the target with `kubectl config current-context` and `kubectl get nodes`.
- Reserve at least two free IPv4 addresses outside the LAN's DHCP pool if both Traefik and Nginx use `LoadBalancer` services. Choose two DNS names that you can point at the Traefik address. [MetalLB Layer 2 configuration](https://metallb.io/configuration/#layer-2-configuration)

On a fresh cluster, install the controllers and wait for them to start. If they are already installed, use the existing installations.

```sh
kubectl apply --server-side -f https://raw.githubusercontent.com/metallb/metallb/v0.16.2/config/manifests/metallb-native.yaml
kubectl create namespace argocd --dry-run=client -o yaml | kubectl apply -f -
kubectl apply --server-side -n argocd -f https://raw.githubusercontent.com/argoproj/argo-cd/v3.6.1/manifests/install.yaml
kubectl apply --server-side -f https://github.com/cert-manager/cert-manager/releases/download/v1.21.3/cert-manager.yaml
kubectl -n metallb-system rollout status deployment/controller --timeout=5m
kubectl -n metallb-system rollout status daemonset/speaker --timeout=5m
kubectl -n argocd rollout status deployment/argocd-repo-server --timeout=5m
kubectl -n argocd rollout status statefulset/argocd-application-controller --timeout=5m
kubectl -n cert-manager rollout status deployment/cert-manager-webhook --timeout=5m
```

For K3s storage and a private lab CA, apply the supplied resources. A different cluster can use an existing StorageClass and ready cert-manager ClusterIssuer via `--storage-class` and `--cluster-issuer`.

```sh
kubectl apply -f infrastructure/storage/k3s-local.yaml
kubectl apply -f infrastructure/tls/lab-ca.yaml
kubectl -n cert-manager wait --for=condition=Ready certificate/lab-root-ca --timeout=2m
kubectl wait --for=condition=Ready clusterissuer/lab-ca --timeout=2m
kubectl -n cert-manager get secret lab-root-ca -o jsonpath='{.data.tls\.crt}' | base64 --decode > lab-root-ca.pem
```

Trust `lab-root-ca.pem` on the browser machine for this private lab. The CA signing key stays in the cluster. For an existing issuer, use its normal trust chain. [cert-manager CA issuer](https://cert-manager.io/docs/configuration/ca/)

## Deploy a GitOps release

Push the project to GitHub and let the **Verify and release the lab** workflow finish on `main`. It smoke-tests the container, publishes the Linux AMD64 image to GHCR, and creates or advances `lab-releases` with the image digest. GitHub Actions needs permission to write that branch and package. For a private repository, configure Argo CD repository credentials. For a private GHCR package, create a registry pull Secret in `gitops-lab` and pass its name with `--image-pull-secret`. [GHCR authentication](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)

Run from the project directory. Replace the example repository, DNS names, and address pool with your own values. Nginx is always probed. Add `--probe-url` once per additional HTTP(S) endpoint you operate. Use endpoints that return a 2xx response directly. HTTPS targets must present a certificate trusted by the exporter.

```sh
python3 scripts/deploy-lab.py \
  --git-repo https://github.com/OWNER/REPOSITORY.git \
  --python-host status.lab.example.test \
  --grafana-host grafana.lab.example.test \
  --metallb-pool 192.0.2.200-192.0.2.210 \
  --probe-url http://nas.lab.example.test/health
```

To use a local build for an initial cluster check, omit `--git-repo`. On single-node K3s, `docker build -t gitops-reference:local src` followed by `docker save gitops-reference:local | sudo k3s ctr images import -` makes the image available to the node. For a different image, pass `--image` with its tag or digest.

## See the services working

```sh
kubectl -n argocd get applications
kubectl -n gitops-lab get pods,services,ingresses,certificates
kubectl get services -A -l app.kubernetes.io/name=traefik
kubectl -n monitoring get pods,pvc,certificates,probe,prometheusrule
```

1. Point the status and Grafana DNS names at the Traefik service's external IP. Open the status hostname over HTTPS and sign in as `lab`. Retrieve the initial password with `kubectl -n gitops-lab get secret status-auth -o jsonpath='{.data.password}' | base64 --decode`. If you supplied your own Secret, use its `username` and `password` values.
2. Open the external IP of `nginx-service` from the lab LAN. MetalLB assigns and advertises this address. Prometheus probes the Nginx service from inside the cluster every 30 seconds.
3. Open Grafana over HTTPS and select **Lab service uptime** to see availability, probe latency, and observed uptime. Sign in as `admin` or the user in your existing `grafana-admin` Secret. Retrieve the password with `kubectl -n monitoring get secret grafana-admin -o jsonpath='{.data.admin-password}' | base64 --decode`.
4. Use `kubectl -n argocd port-forward service/argocd-server 8443:443` to open [Argo CD](https://localhost:8443/) on the machine running `kubectl`. Sign in as `admin` with the initial password from `kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 --decode`. With GitOps enabled, both `lab-workloads` and `kube-prometheus-stack` should become `Synced` and `Healthy`. [Argo CD access instructions](https://argo-cd.readthedocs.io/en/stable/getting_started/#3-access-argo-cd)

The five-minute `LabEndpointDown` alert appears in Alertmanager. Use `kubectl -n monitoring port-forward service/monitoring-kube-prometheus-alertmanager 9093:9093` to inspect it at [localhost:9093](http://localhost:9093/). To forward notifications, set `LAB_ALERT_WEBHOOK_URL` in your deployment environment and rerun the same deployment command. The script stores the URL in a Secret. The receiver must accept Alertmanager's webhook JSON. [Alertmanager routing](https://prometheus-operator.dev/docs/developer/alerting/)

For an alert drill, add an extra probe target such as `http://nginx-service.gitops-lab.svc.cluster.local/alert-test-missing` while keeping the existing targets. The 404 should trigger `LabEndpointDown` after five minutes. Rerun deployment with your normal target list to clear the test probe.

## Roll back an application release

Once at least two releases exist, check out `lab-releases` from a clean working tree, pull it, and inspect its history. Revert the latest bad release commit and push the revert to `lab-releases`. Argo CD syncs the previous image digest and manifests. A later successful build on `main` publishes a new release.

```sh
git fetch origin lab-releases
git switch lab-releases
git pull --ff-only origin lab-releases
git log -5 --oneline
git revert HEAD
git push origin lab-releases
```

Use the [recovery guide](recovery.md) for scheduled monitoring backups and a restore drill.

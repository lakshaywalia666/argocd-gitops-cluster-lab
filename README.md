# GitOps Cluster Lab

A learning lab combining a Flask reference workload, Nginx Kubernetes manifests, a MetalLB pool example and an Argo CD monitoring application.

## Status

The Python workload is verified in a fresh local Docker build. Kubernetes, MetalLB, Argo CD and monitoring deployment are reference configuration and were not provisioned in this review. No live cluster or high-availability claim is made.

## Run the reference workload

`docker build -t gitops-reference src`

`docker run --rm -p 127.0.0.1:8080:8080 gitops-reference`

Open http://localhost:8080/. The container hostname identifies only this disposable local workload.

## Cluster references

- `apps/`: sample Python/Nginx workloads and MetalLB configuration
- `infrastructure/monitoring/`: Argo CD application for kube-prometheus-stack

Replace the reserved documentation address pool and `.example.test` hosts with values for your own lab before applying. Create the `grafana-admin` Kubernetes Secret securely with `admin-user` and `admin-password` keys; no Grafana password is stored in source. Build and configure your own workload image reference before cluster deployment. A public Git repository does not require a GitHub token for anonymous reads.

Old cluster screenshots and password-bearing setup instructions were removed from history.

![Running local reference workload](docs/reference-workload.jpg)

By [Lakshay Walia](https://lakshaywalia.com).

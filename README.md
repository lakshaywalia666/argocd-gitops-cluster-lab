# GitOps Cluster Lab

A GitOps lab for running a private service status page on a Kubernetes server. GitHub Actions verifies and publishes the Flask image, Argo CD deploys the image by digest, and Prometheus and Grafana track service uptime and latency.

## Run the reference workload

```sh
docker build -t gitops-reference:local src
docker run --rm -p 127.0.0.1:8080:8080 gitops-reference:local
```

Open [localhost:8080](http://localhost:8080/). The standalone preview displays the status page and hostname. The full lab connects it to Prometheus and requires a login over HTTPS.

## Run the full lab

Follow the [local server deployment guide](docs/local-server.md) for GitOps releases, private HTTPS, and monitoring. Use the [recovery guide](docs/recovery.md) to configure off-host backups and verify a restore.

By [Lakshay Walia](https://lakshaywalia.com).

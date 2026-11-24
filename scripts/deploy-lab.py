import argparse
from base64 import b64encode
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit


REPO = Path(__file__).resolve().parents[1]
CLUSTER = "https://kubernetes.default.svc"
LAB_LABELS = {"app.kubernetes.io/part-of": "gitops-cluster-lab"}


def hostname(value):
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    if len(value) > 253 or not re.fullmatch(rf"{label}(?:\.{label})*", value):
        raise argparse.ArgumentTypeError("enter a lowercase DNS hostname")
    return value


def address_pool(value):
    try:
        first, separator, last = value.partition("-")
        if separator:
            if ipaddress.IPv4Address(first) > ipaddress.IPv4Address(last):
                raise ValueError("the starting address exceeds the ending address")
        elif "/" in value:
            return str(ipaddress.IPv4Network(value))
        else:
            raise ValueError("enter an IPv4 range or CIDR")
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error
    return value


def endpoint(value):
    try:
        url = urlsplit(value)
        if (
            url.scheme not in {"http", "https"} or not url.hostname
            or url.username is not None or url.query or url.fragment
            or any(character.isspace() or ord(character) < 32 for character in value)
        ):
            raise ValueError
        _ = url.port
    except ValueError as error:
        raise argparse.ArgumentTypeError("enter an HTTP(S) URL without credentials, query, or fragment") from error
    return value


def manifest(api_version, kind, name, namespace=None, **fields):
    metadata = {"name": name}
    if namespace:
        metadata["namespace"] = namespace
    return {"apiVersion": api_version, "kind": kind, "metadata": metadata, **fields}


def workload_patches(args):
    ingress = [
        {"op": "replace", "path": "/spec/rules/0/host", "value": args.python_host},
        {"op": "replace", "path": "/spec/tls/0/hosts/0", "value": args.python_host},
        {
            "op": "replace",
            "path": "/metadata/annotations/cert-manager.io~1cluster-issuer",
            "value": args.cluster_issuer,
        },
    ]
    patches = [{
        "target": {"kind": "Ingress", "name": "python-api-ingress"},
        "patch": json.dumps(ingress),
    }]
    deployment = []
    if args.image:
        deployment.append({
            "op": "replace", "path": "/spec/template/spec/containers/0/image", "value": args.image,
        })
    if args.image_pull_secret:
        deployment.append({
            "op": "add", "path": "/spec/template/spec/imagePullSecrets",
            "value": [{"name": args.image_pull_secret}],
        })
    if deployment:
        patches.append({
            "target": {"kind": "Deployment", "name": "python-api-deployment"},
            "patch": json.dumps(deployment),
        })
    return patches


def deploy(args):
    command = ["kubectl"]
    if args.context:
        command.extend(["--context", args.context])

    def kube(*arguments, manifest=None, capture=False):
        return subprocess.run(
            command + list(arguments),
            input=manifest,
            stdout=subprocess.PIPE if capture else None,
            text=True,
            check=True,
        ).stdout

    def apply(resource):
        kube("apply", "--server-side", "-f", "-", manifest=json.dumps(resource))

    def ensure_secret(namespace, name, username_key, password_key, username):
        existing = kube(
            "-n", namespace, "get", "secret", name, "--ignore-not-found", "-o", "name", capture=True,
        )
        if not existing.strip():
            secret = manifest(
                "v1", "Secret", name, namespace, type="Opaque",
                stringData={username_key: username, password_key: secrets.token_urlsafe(24)},
            )
            kube("create", "-f", "-", manifest=json.dumps(secret))

    pool = (REPO / "apps/nginx/metallb-config.yaml").read_text(encoding="utf-8")
    pool = pool.replace("192.0.2.200-192.0.2.210", args.metallb_pool)
    monitoring = (REPO / "infrastructure/monitoring/prometheus-stack.yaml").read_text(
        encoding="utf-8"
    )
    monitoring = (
        monitoring.replace("grafana.example.test", args.grafana_host)
        .replace("lab-ca\n", f"{args.cluster_issuer}\n")
        .replace("lab-local\n", f"{args.storage_class}\n")
    )
    patches = workload_patches(args)

    kube("get", "ingressclass", "traefik")
    kube("get", "storageclass", args.storage_class)
    kube(
        "wait", "--for=condition=Established", "--timeout=60s",
        "crd/applications.argoproj.io",
        "crd/ipaddresspools.metallb.io",
        "crd/l2advertisements.metallb.io",
        "crd/clusterissuers.cert-manager.io",
    )
    kube("wait", "--for=condition=Ready", f"clusterissuer/{args.cluster_issuer}", "--timeout=120s")
    for namespace in ("gitops-lab", "monitoring"):
        apply(manifest("v1", "Namespace", namespace))
    if args.image_pull_secret:
        kube("-n", "gitops-lab", "get", "secret", args.image_pull_secret)
    ensure_secret("monitoring", "grafana-admin", "admin-user", "admin-password", "admin")
    ensure_secret("gitops-lab", "status-auth", "username", "password", "lab")

    kube("-n", "metallb-system", "apply", "--server-side", "-f", "-", manifest=pool)
    kube("-n", "argocd", "apply", "--server-side", "-f", "-", manifest=monitoring)
    if args.git_repo:
        apply(manifest("argoproj.io/v1alpha1", "Application", "lab-workloads", "argocd", spec={
            "project": "default",
            "source": {
                "repoURL": args.git_repo, "targetRevision": "lab-releases", "path": "deploy/release",
                "kustomize": {"patches": patches},
            },
            "destination": {"server": CLUSTER, "namespace": "gitops-lab"},
            "syncPolicy": {"automated": {"prune": True, "selfHeal": True}},
        }))
    else:
        scratch = REPO / "vendor"
        scratch.mkdir(exist_ok=True)
        with TemporaryDirectory(prefix="lab-manifests-", dir=scratch) as work:
            kustomization = {
                "apiVersion": "kustomize.config.k8s.io/v1beta1", "kind": "Kustomization",
                "resources": ["../../deploy/release"], "patches": patches,
            }
            (Path(work) / "kustomization.yaml").write_text(json.dumps(kustomization), encoding="utf-8")
            resources = kube("kustomize", work, capture=True)
        kube("-n", "gitops-lab", "apply", "--server-side", "-f", "-", manifest=resources)

    for filename in ("blackbox.yaml", "uptime-dashboard.yaml"):
        kube("-n", "monitoring", "apply", "--server-side", "-f", str(REPO / "infrastructure/monitoring" / filename))

    crds = ["crd/probes.monitoring.coreos.com", "crd/prometheusrules.monitoring.coreos.com"]
    if args.alert_webhook:
        crds.append("crd/alertmanagerconfigs.monitoring.coreos.com")
    kube("wait", "--for=create", "--timeout=5m", *crds)
    kube("wait", "--for=condition=Established", "--timeout=60s", *crds)
    kube(
        "-n", "monitoring", "apply", "--server-side", "-f",
        str(REPO / "infrastructure/monitoring/uptime-rules.yaml"),
    )

    targets = list(dict.fromkeys(["http://nginx-service.gitops-lab.svc.cluster.local/", *args.probe_url]))
    probe = manifest("monitoring.coreos.com/v1", "Probe", "lab-endpoints", "monitoring", spec={
        "jobName": "lab-endpoints", "interval": "30s", "scrapeTimeout": "8s", "module": "lab_http",
        "prober": {"url": "lab-blackbox.monitoring.svc.cluster.local:9115"},
        "targets": {"staticConfig": {"static": targets}},
    })
    probe["metadata"]["labels"] = LAB_LABELS
    apply(probe)

    if args.alert_webhook:
        apply(manifest("v1", "Secret", "lab-alert-webhook", "monitoring", type="Opaque", data={
            "url": b64encode(args.alert_webhook.encode()).decode("ascii"),
        }))
        config = manifest("monitoring.coreos.com/v1alpha1", "AlertmanagerConfig", "lab-alerts", "monitoring", spec={
            "route": {
                "receiver": "lab-webhook",
                "matchers": [{"name": "alertname", "matchType": "=", "value": "LabEndpointDown"}],
            },
            "receivers": [{"name": "lab-webhook", "webhookConfigs": [{
                "urlSecret": {"name": "lab-alert-webhook", "key": "url"}, "sendResolved": True,
            }]}],
        })
        config["metadata"]["labels"] = LAB_LABELS
        apply(config)


def main():
    parser = argparse.ArgumentParser(description="Deploy the lab to an existing Kubernetes cluster.")
    parser.add_argument("--python-host", required=True, type=hostname)
    parser.add_argument("--grafana-host", required=True, type=hostname)
    parser.add_argument("--metallb-pool", required=True, type=address_pool)
    release = parser.add_mutually_exclusive_group()
    release.add_argument("--git-repo", type=endpoint, help="repository with the lab-releases branch")
    release.add_argument("--image", help="manual deployment image (default gitops-reference:local)")
    parser.add_argument("--image-pull-secret", type=hostname, help="existing pull Secret in gitops-lab")
    parser.add_argument("--cluster-issuer", default="lab-ca", type=hostname)
    parser.add_argument("--storage-class", default="lab-local", type=hostname)
    parser.add_argument("--probe-url", action="append", type=endpoint, default=[], help="additional HTTP(S) endpoint")
    parser.add_argument("--context", help="kubectl context to use, defaults to the current context")
    args = parser.parse_args()
    if args.python_host == args.grafana_host:
        parser.error("the Flask and Grafana Ingress hostnames must be different")
    if args.image and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@-]*", args.image):
        parser.error("enter a container image reference for --image")
    if args.git_repo and not args.git_repo.startswith("https://"):
        parser.error("--git-repo requires an HTTPS repository URL")
    args.alert_webhook = os.environ.get("LAB_ALERT_WEBHOOK_URL")
    if args.alert_webhook:
        try:
            webhook = urlsplit(args.alert_webhook)
            if webhook.scheme != "https" or not webhook.hostname or webhook.username is not None or webhook.fragment:
                raise ValueError
            _ = webhook.port
        except ValueError:
            parser.error("LAB_ALERT_WEBHOOK_URL must be an HTTPS URL without embedded credentials")
    try:
        deploy(args)
    except (OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Deployment failed: {error}\n")


if __name__ == "__main__":
    main()

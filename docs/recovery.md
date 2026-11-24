# Back up and restore monitoring

Prometheus, Grafana, and Alertmanager use PVCs. The K3s `lab-local` class provisions Kubernetes `local` volumes, which stay on the node. Off-host backups cover loss of that disk. [Local Path Provisioner volume types](https://github.com/rancher/local-path-provisioner#volume-types)

## Configure a backup location

Install Velero with the plugin for your object store, the node agent (`--use-node-agent`), and a default backup location on a different machine or storage service. Configure the node agent's kubelet root if your cluster uses a non-default path. Check that the monitor pods are running and the three monitoring PVCs are bound. File system backups read mounted volumes, so a restore drill is the check that the application data is usable. [Velero File System Backup](https://velero.io/docs/main/file-system-backup/)

```sh
kubectl -n velero get backupstoragelocation
kubectl -n velero rollout status daemonset/node-agent --timeout=5m
kubectl -n monitoring get pvc
kubectl apply -f infrastructure/backup/monitoring-schedule.yaml
velero backup create lab-monitoring-first --from-schedule lab-monitoring-daily --wait
velero backup describe lab-monitoring-first --details
kubectl -n velero get podvolumebackups -l velero.io/backup-name=lab-monitoring-first
```

Confirm the backup and pod volume backups completed. In the detailed output, check for the Grafana, Prometheus, and Alertmanager data volumes. The supplied schedule runs daily at 02:00 India Standard Time and retains backups for 30 days. The object store also receives monitoring namespace Secrets, so restrict access to the backup bucket.

## Run a restore drill

Use a separate test cluster with the same StorageClass name and the monitoring CRDs installed. Configure Velero there with the same backup location in read-only mode and the same backup repository credentials. Wait for the backup to appear. Run the restore into an empty `monitoring` namespace before registering the monitoring Application in Argo CD. Excluding the lab's Alertmanager routing objects keeps the drill from sending real notifications.

```sh
kubectl config current-context
velero backup get
velero restore create lab-monitoring-drill --from-backup lab-monitoring-first \
  --exclude-resources alertmanagerconfigs.monitoring.coreos.com --wait
velero restore describe lab-monitoring-drill --details
kubectl -n velero get podvolumerestores -l velero.io/restore-name=lab-monitoring-drill
kubectl -n monitoring get pods,pvc
```

Verify that the volume restores completed and the PVCs bound. Open Grafana and query Prometheus for samples from before the restore. Verify Alertmanager data if you had silences in the backup. Record the backup used, which data came back, and how long recovery took. If the restore points to the original node or storage, review Velero's volume restore output and provision a matching storage class before relying on the backup. [Velero restore reference](https://velero.io/docs/main/restore-reference/)

For a new production cluster, reapply the bootstrap configuration after verifying the recovered data. Recreate any Git repository and registry credentials. If you use the private lab CA, keep a protected copy of its signing Secret through your cluster's secret backup process or issue a new CA and update client trust. The monitoring schedule covers the `monitoring` namespace.

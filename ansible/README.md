# Driftwatch Ansible

## Role: `driftwatch_refresh`

Installs a `/etc/cron.d/driftwatch-refresh` job that runs `scripts/publish_report.sh` from a Driftwatch checkout. That script runs the compose `refresh` service, then publishes `data/report-cache.json` to `DRIFTWATCH_REPORT_CACHE_OUTPUT` (local `cp` or `aws s3 cp`).

### Required / important variables

| Variable | Default | Notes |
| --- | --- | --- |
| `driftwatch_repo_path` | `/opt/driftwatch` | Existing checkout with `compose.yaml` |
| `driftwatch_refresh_user` | `driftwatch` | Cron + file owner |
| `driftwatch_compose_cmd` | `podman compose` | Or `docker compose` |
| `driftwatch_refresh_schedule` | `30 6 * * *` | cron.d expression |
| `driftwatch_report_cache_output` | `""` | Path or `s3://…`; empty keeps `data/report-cache.json` |
| `driftwatch_refresh_log_file` | `/var/log/driftwatch-refresh.log` | Cron stdout/stderr |
| `driftwatch_ensure_prereqs` | `true` | Install compose engine, cron, and awscli for S3 |
| `driftwatch_clone_repo` | `false` | Set `true` + `driftwatch_git_repo` to clone |

AWS credentials are **not** managed here. For `s3://` output, ensure the cron user can run `aws s3 cp` (instance role, `~/.aws`, or env vars).

### Run

Inventory (`inventory.ini`):

```ini
[driftwatch_refresh]
report-builder.example.com
```

Playbook:

```bash
ansible-playbook -i inventory.ini ansible/playbooks/deploy_refresh_cron.yml \
  -e driftwatch_repo_path=/opt/driftwatch \
  -e driftwatch_compose_cmd='podman compose' \
  -e driftwatch_report_cache_output=s3://my-bucket/driftwatch/report-cache.json \
  -e driftwatch_refresh_schedule='30 6 * * *'
```

Local-file publish example:

```bash
ansible-playbook -i inventory.ini ansible/playbooks/deploy_refresh_cron.yml \
  -e driftwatch_repo_path=/opt/driftwatch \
  -e driftwatch_report_cache_output=/var/lib/driftwatch/report-cache.json
```

Roles are resolved relative to `ansible/` when you set `ANSIBLE_ROLES_PATH` or run from this tree with:

```bash
cd ansible && ansible-playbook -i ../inventory.ini playbooks/deploy_refresh_cron.yml
```

Or add to `ansible.cfg`:

```ini
[defaults]
roles_path = roles
```

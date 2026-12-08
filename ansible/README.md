# Driftwatch Ansible

## Role: `driftwatch_refresh`

Installs a `/etc/cron.d/driftwatch-refresh` job that runs `scripts/publish_report.sh` from a Driftwatch checkout.

Flow:

1. Prepare ephemeral `DRIFTWATCH_DATA_DIR` (default `/tmp/driftwatch`), seed `ignore.txt` from the repo
2. `compose run --rm refresh` with that dir mounted at `/app/data`
3. Publish with `aws s3 sync` (prefix) or `aws s3 cp` (`.json` object), or local `cp`
4. Delete the local data dir **only after** publish succeeds

### Required / important variables

| Variable | Default | Notes |
| --- | --- | --- |
| `driftwatch_repo_path` | `/opt/driftwatch` | Existing checkout with `compose.yaml` |
| `driftwatch_refresh_user` | `driftwatch` | Cron + file owner |
| `driftwatch_compose_cmd` | `podman compose` | Or `docker compose` |
| `driftwatch_data_dir` | `/tmp/driftwatch` | Ephemeral host volume for refresh |
| `driftwatch_refresh_schedule` | `30 6 * * *` | cron.d expression |
| `driftwatch_s3_uri` | `""` | Preferred S3 prefix or object URI |
| `driftwatch_report_cache_output` | `""` | Fallback path or `s3://…` |
| `driftwatch_refresh_log_file` | `/var/log/driftwatch-refresh.log` | Cron stdout/stderr |
| `driftwatch_ensure_prereqs` | `true` | Install compose engine, cron, and awscli for S3 |
| `driftwatch_clone_repo` | `false` | Set `true` + `driftwatch_git_repo` to clone |

AWS credentials are **not** managed here. For `s3://` destinations, ensure the cron user can run `aws s3 sync` / `aws s3 cp` (instance role, `~/.aws`, or env vars in the env file / user environment).

### Run

Inventory (`inventory.ini`):

```ini
[driftwatch_refresh]
report-builder.example.com
```

Playbook (S3 prefix sync — recommended):

```bash
ansible-playbook -i inventory.ini ansible/playbooks/deploy_refresh_cron.yml \
  -e driftwatch_repo_path=/opt/driftwatch \
  -e driftwatch_compose_cmd='podman compose' \
  -e driftwatch_data_dir=/tmp/driftwatch \
  -e driftwatch_s3_uri=s3://my-bucket/driftwatch/ \
  -e driftwatch_refresh_schedule='30 6 * * *'
```

S3 single-object example:

```bash
ansible-playbook -i inventory.ini ansible/playbooks/deploy_refresh_cron.yml \
  -e driftwatch_repo_path=/opt/driftwatch \
  -e driftwatch_s3_uri=s3://my-bucket/driftwatch/report-cache.json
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

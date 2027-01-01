<p align="center">
  <img src="docs/assets/banner.png" alt="ServerKit-Infra: everything you need to set up your Ubuntu server" width="100%">
</p>

<p align="center">
  <a href="https://github.com/writchcraft/ServerKit-Infra/actions/workflows/ci.yml"><img src="https://github.com/writchcraft/ServerKit-Infra/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/writchcraft/ServerKit-Infra/releases"><img src="https://img.shields.io/github/v/release/writchcraft/ServerKit-Infra?label=release&color=e95420" alt="Latest release"></a>
  <img src="https://img.shields.io/badge/ubuntu-24.04_LTS-5e2750" alt="Ubuntu 24.04 LTS">
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-5e2750" alt="MIT licence"></a>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/demo.md">Demo</a> ·
  <a href="docs/configuration.md">Configuration</a> ·
  <a href="docs/architecture.md">Architecture</a> ·
  <a href="docs/security.md">Security</a>
</p>

ServerKit is a set of **Ansible** playbooks that take a fresh Ubuntu server and set up everything around it: admin accounts, firewall, SSH, security updates, and optional Docker, PostgreSQL and monitoring. Run it again and nothing changes unless something has drifted.

The part I cared about most was keeping access to the server while changing how people sign in. **If I change the SSH port before the firewall allows it, I can lock myself out.** ServerKit opens the new port first, proves a fresh login works, and rolls back on its own if it doesn't.

## What ServerKit configures

| Tool | How I used it |
|---|---|
| Ubuntu, UFW and Fail2ban | Set up users, block incoming traffic by default and limit repeated login attempts. |
| Ansible Vault | Encrypt passwords in the project configuration. |
| Docker Compose | Run the monitoring tools together and control which addresses they listen on. |
| PostgreSQL | Set up databases and user access, require encrypted remote connections and schedule nightly backups. |
| Node Exporter, Prometheus and Grafana | Collect server measurements, store them over time and display them on a [dashboard](ansible/roles/monitoring/files/dashboards/serverkit-host.json). |

## Supported platforms

- **Target:** Ubuntu Server 24.04 LTS (amd64, arm64). Preflight refuses anything else.
- **Control machine:** Linux, macOS or WSL2 with Python 3.10+, ansible-core 2.17–2.18.

## Quick start

```bash
git clone https://github.com/writchcraft/ServerKit-Infra.git
cd ServerKit-Infra
python3 -m venv .venv && . .venv/bin/activate
make deps
```

Create a VM (or set `ansible_host` for your own in
`ansible/inventories/development/host_vars/serverkit-dev.yml`):

```bash
scripts/dev-vm.sh up
```

Review `ansible/inventories/development/group_vars/all/main.yml`, then
generate secrets:

```bash
scripts/init-vault.sh development
export ANSIBLE_VAULT_PASSWORD_FILE=~/.config/serverkit/development.vault-pass
```

Run these steps on a test server. The playbooks change accounts, SSH access and firewall settings.

```bash
make bootstrap     # once: creates the admin user as "ubuntu"
make deploy        # ansible-playbook playbooks/server.yml
make verify        # ansible-playbook playbooks/verify.yml
make idempotency   # second run must report changed=0
```

Every `make` target is a thin wrapper that prints the `ansible-playbook`
command it runs. `make help` lists them.

## Check a server after deployment

| Question | Command | What I look for |
|---|---|---|
| Are the services working? | `make verify` | The expected ports, settings and service responses in the verification report. |
| Has anyone edited a managed file? | `make drift` | Differences from the baseline I approved for this host. |
| Can I restore the data? | `make restore-test` | Matching table counts in a disposable database. The default run uses sample data. |
| Will another deployment change anything? | `make idempotency` | A second deployment that reports `changed=0`. This command runs the playbook again and can apply changes. |

### What changed since the last deployment?

I added a read-only check for configuration changes. If someone edits a file by hand or loosens its permissions, I want to see exactly which settings need attention before I decide whether to redeploy.

![Example drift report showing Docker permissions and journal configuration changes](docs/screenshots/drift.png)

I used sample file metadata for this example. The Docker file changed permissions and the journal settings changed content. The [Ansible playbook](ansible/playbooks/drift.yml) reads SHA-256 fingerprints, permissions and numeric owner and group IDs. The [Python comparison](scripts/drift.py) runs on the control machine and keeps file contents out of the report.

1. After deploying and reviewing a known-good server, run `make drift-baseline ENV=development` once.
2. Run `make drift ENV=development` whenever you want to compare the server with that baseline. A difference fails the check and produces `reports/drift/<host>.html`.
3. Investigate unexpected changes. After an intentional change, archive the old `<host>.baseline.json` outside the report folder and approve a new baseline. The command refuses to overwrite an existing baseline.

Use distinct inventory hostnames across environments. Keep baseline files private and protected from edits. By default the check covers five paths for SSH, journald, automatic updates, Fail2ban and Docker. Override `drift_paths` in the inventory to adjust the list. An optional file absent at approval is recorded as absent. The check flags a change in file type or scope but doesn't inspect runtime settings or repair anything automatically.

### Can I get the database back?

I wanted to check whether I could actually use a backup. I wrote a [Python recovery test](scripts/recovery.py) that starts a temporary PostgreSQL server, restores a backup into a new database and compares the restored row counts with the numbers I expected. It shuts the server down and removes the temporary data after the test.

![PostgreSQL recovery report showing matching counts for 100 accounts, 2,500 orders and 7,500 items](docs/screenshots/recovery.png)

I ran this example with PostgreSQL 18.4 and three linked tables of sample data. I also [tested a damaged archive and incorrect counts](scripts/test_recovery.py) to make sure a failed check stops the run.

#### Try a recovery drill

Use Python 3.10+ and a non-root account with PostgreSQL server and client tools on your PATH. On Ubuntu you can run `export PATH="$(pg_config --bindir):$PATH"` after installing PostgreSQL. Run these commands from the repository root.

```bash
make restore-test
make recovery-report
```

The default run creates a sample backup with `pg_dump`. Open `reports/recovery.html` in a browser or use `reports/recovery.json` in automation. The same drill runs in GitHub Actions. On Windows, use `python scripts/recovery.py` directly.

For a trusted custom-format dump from the [nightly backup job](ansible/roles/postgres/templates/serverkit-pg-backup.sh.j2), create a JSON file of expected counts from the same snapshot, such as `{"public.orders":2500}`. Use lowercase schema and table names. Run `make restore-test ARCHIVE=/path/to/orders.dump MANIFEST=/path/to/counts.json` on an isolated test machine. Only restore trusted dumps because they can execute SQL. Keep reports private if they contain operational table names.

This checks the archive and counts for the listed tables. It skips ownership and permissions, and doesn't compare every value, recover cluster roles or test off-site storage.

## How I handled remote access

SSH is how I sign in to a server remotely. I used **Ansible** to turn the setup steps into a playbook, a list of instructions written in YAML. The order of those instructions matters.

1. [Create the admin account](ansible/playbooks/bootstrap.yml) and check that its key works and it can run admin commands.
2. [Update the firewall](ansible/roles/firewall) to allow the new port while keeping the old one available during the change.
3. [Apply the SSH settings](ansible/roles/ssh) and try a fresh login from the machine running Ansible. If the change goes unconfirmed, a timer rolls it back after five minutes.

![Annotated excerpt from server.yml showing the firewall before SSH and Docker before monitoring](docs/screenshots/playbook.png)

*Walkthrough of the [Ansible playbook](ansible/playbooks/server.yml). Each role groups the tasks for one part of the server.*

## How I know the setup worked

I wrote a [verification playbook](ansible/playbooks/verify.yml) to check the running server. For example, it looks for ports that are accessible from outside when they should be private. It saves the results in a Markdown report.

I also used **GitHub Actions** to run the setup twice on the same Ubuntu machine. The [recorded CI run](https://github.com/writchcraft/ServerKit-Infra/actions/runs/50320625097) passed and the second run reported **`changed=0`**. Ansible found nothing left to change. That's what *idempotent* means here.

The GitHub runner already includes Docker and PostgreSQL. The [Multipass walkthrough](docs/demo.md) explains how to repeat the test on a fresh virtual machine. I haven't included results from that separate test.

<details>
<summary>Architecture, ports and deployment steps</summary>

## Architecture

```mermaid
flowchart TB
    CTRL["Control machine<br/>inventory + vault + playbooks"]
    CTRL -- "Ansible over SSH" --> SRV

    subgraph SRV["Fresh Ubuntu 24.04 server"]
        direction TB
        BASE["common<br/>baseline"] --> USERS["users<br/>admins, keys, sudo"]
        USERS --> FW["firewall<br/>UFW"]
        FW --> SSH["ssh<br/>hardening + rollback"]
        SSH --> SEC["security<br/>updates, fail2ban, sysctl"]
        SEC --> DOCKER["docker"]
        DOCKER --> PG["postgres"]
        PG --> MON["monitoring<br/>Prometheus, Grafana"]
    end

    SRV -- "verify.yml" --> REPORT["reports/verify-host.md"]
```

I split deployment and verification across four playbooks.

| Playbook | Connects as | Purpose |
|---|---|---|
| `bootstrap.yml` | image user (`ubuntu`) | Create admins, then **prove** key login and sudo work before anything is locked down |
| `server.yml` | admin | Apply all roles; idempotent |
| `verify.yml` | admin | Read-only checks, report, fail on critical problems |
| `drift.yml` | admin | Read file metadata and compare it on the control machine |

What ends up running, and what is reachable:

| Port | Service | Default exposure |
|---|---|---|
| 22 | sshd | Public, rate-limited, keys only |
| 5432 | PostgreSQL | localhost; listed networks only, over TLS |
| 9090 | Prometheus | 127.0.0.1 |
| 9100 | node_exporter | 127.0.0.1 |
| 3000 | Grafana | 127.0.0.1, reached with `ssh -L` |

More in [docs/architecture.md](docs/architecture.md).

## Deployment flow

1. **Prepare a VM**: any fresh Ubuntu 24.04 server you can reach over SSH with a key (`scripts/dev-vm.sh up` creates one locally).
2. **Configure the inventory**: hosts in `hosts.yml`, environment settings in `group_vars/all/main.yml`.
3. **Configure variables**: admins, feature switches, service settings ([docs/configuration.md](docs/configuration.md)).
4. **Configure the vault**: `scripts/init-vault.sh <env>` generates and encrypts secrets ([docs/secrets.md](docs/secrets.md)).
5. **Run the playbooks**: `bootstrap.yml` once, then `server.yml`.
6. **Run verification**: `verify.yml` writes `reports/verify-<host>.md`.
7. **Rerun to confirm idempotency**: `scripts/idempotency-check.sh` fails if anything reports `changed`.

</details>

<details>
<summary>Role reference, security settings and automated tests</summary>

## Roles

| Role | Responsibility |
|---|---|
| [`common`](ansible/roles/common) | Hostname (and stops cloud-init resetting it), timezone, locale, apt baseline and upgrades, timesyncd (or existing chrony), journald limits, reboot detection |
| [`users`](ansible/roles/users) | Validates and creates admins, exclusive authorized keys, `sshusers` group, per-user sudoers file, locks default accounts, never deletes home directories |
| [`firewall`](ansible/roles/firewall) | UFW defaults, SSH rule (rate-limited, source-restricted), extra and explicitly removed rules, keeps the current port open during SSH port moves |
| [`ssh`](ansible/roles/ssh) | Lockout guards, moves sshd off socket activation, drop-in config, validate, rollback timer, reload, fresh-login proof |
| [`security`](ansible/roles/security) | unattended-upgrades policy, fail2ban jail (tested before restart), kernel network parameters, optional service masking |
| [`docker`](ansible/roles/docker) | Docker CE repo (deb822), Engine and Compose, `daemon.json` validated by `dockerd --validate`, docker group, stack and data directories |
| [`postgres`](ansible/roles/postgres) | PGDG repo, cluster settings drop-in, templated `pg_hba.conf`, roles and databases, validate → reload → restart-if-pending handlers, backup timer |
| [`monitoring`](ansible/roles/monitoring) | node_exporter, Compose stack with host networking, `promtool`-validated config and alert rules, Grafana provisioning, vault-driven admin password |

## Security

The decisions that matter most (all explained in [docs/security.md](docs/security.md)):

- **Replacement access before removal.** Password and root logins are disabled only after a new key-based admin session has succeeded.
- **SSH rollback.** Each change is validated twice, applied, then confirmed by a fresh login from the control machine. A `systemd-run` timer rolls back unconfirmed changes after 5 minutes.
- **Docker can't silently bypass the firewall.** Published container ports skip UFW, so ServerKit's containers use host networking with explicit bind addresses. `verify.yml` fails on any unexpected public listener.
- **No copy-pasted hardening.** OpenSSH's maintained crypto defaults are kept. Only sysctl values that differ from Ubuntu's defaults are set. Every setting has a reason in the docs.
- **Handling secrets.** Ansible Vault, placeholders rejected at runtime, `no_log` on sensitive tasks, passwords passed on stdin.
- **Least exposure by default.** Only SSH is public. PostgreSQL and Grafana open ports only when you list who may connect.

## Testing

| Check | Tool |
|---|---|
| YAML and Ansible style | `yamllint`, `ansible-lint` (production profile) |
| Playbook structure | `ansible-playbook --syntax-check` |
| Shell scripts | `shellcheck` |
| Real deployment | CI job on a GitHub `ubuntu-24.04` VM: bootstrap locally, then deploy over real SSH to itself |
| Does it work? | `verify.yml` (28 checks in the CI and development inventories; report shown on the run page and uploaded as an artifact) |
| Idempotency | second `server.yml` run in CI must report `changed=0`; the gate script has its own test (`scripts/test-idempotency-check.sh`) |

The CI inventory sets `common_upgrade_packages: false`, so a package that
Ubuntu publishes between the two deployments cannot cause a false
idempotency failure. The default (`true`) is unchanged for real deployments.

</details>

## Project structure

```text
ServerKit-Infra/
├── ansible/
│   ├── ansible.cfg
│   ├── inventories/
│   │   ├── development/          one local VM (Multipass)
│   │   ├── production.example/   template for real environments
│   │   └── ci/                   GitHub Actions runner
│   ├── playbooks/
│   │   ├── bootstrap.yml
│   │   ├── server.yml
│   │   ├── verify.yml
│   │   ├── group_vars/all.yml    project constants
│   │   ├── tasks/preflight.yml   shared safety checks
│   │   └── templates/            verification report
│   └── roles/                    common, users, firewall, ssh, security, docker, postgres, monitoring
├── docs/                         architecture, security, configuration, secrets, testing, troubleshooting, demo
├── scripts/
│   ├── drift.py                  compare file metadata with the approved baseline
│   ├── recovery.py               restore a dump and check row counts
│   ├── report_page.py            shared layout for the HTML reports
│   ├── dev-vm.sh                 create/destroy a local Ubuntu VM
│   ├── init-vault.sh             generate an encrypted vault with random secrets
│   └── idempotency-check.sh      fail if a rerun changes anything
├── .github/workflows/ci.yml      lint, syntax, converge, verify, idempotency
├── LICENSE
├── Makefile
├── requirements.yml              Ansible collections
└── requirements-dev.txt          control-node tooling
```

## Limitations

- One distribution. The roles keep distribution-specific parts contained so others can be added ([architecture](docs/architecture.md#adding-another-distribution)).
- PostgreSQL uses Debian's self-signed certificate: TLS is required for remote clients, but not verifiable.
- Backups stay on the server's own disk.
- Alerts are visible in Prometheus and Grafana but not routed anywhere.
- UFW rules removed from configuration must be listed once in `firewall_removed_rules`.
- Grafana is reached through an SSH tunnel unless you expose it yourself; no TLS reverse proxy is included.

## Future work

- **Terraform provisioning layer** (Proxmox or a cloud provider), with a strict split: Terraform creates the VM and network, Ansible configures it, `verify.yml` proves it.
- Off-host backups (restic or pgBackRest to object storage) with a scheduled restore test.
- Alertmanager with routing to email or chat.
- Caddy or nginx reverse proxy with automatic TLS for Grafana.
- postgres_exporter and cAdvisor for database and container metrics.
- Centralised logs (Loki or Vector).
- A second distribution (Debian 12) in the CI matrix.
- An opt-in, documented CIS-aligned role.

## License

[MIT](LICENSE) © 2026 writchcraft

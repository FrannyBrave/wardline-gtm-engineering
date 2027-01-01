# Real sandbox run

This run uses synthetic Wardline accounts. It stays offline until you add keys and pass `--apply`. CI never calls HubSpot, Salesforce, Slack, Apollo, or n8n.

## What you need to set up by hand

1. A free HubSpot developer test account and a private app token.
2. A free Salesforce Developer Edition org, plus the Account custom fields listed below.
3. A Slack test channel and an incoming webhook for that channel.
4. A local n8n install if you want to import the signal router workflow.
5. A `.env` file copied from `.env.example`. Put keys only in `.env`. Never commit `.env`.

## Keys that go in `.env`

Leave a name blank to keep that service off.

```bash
HUBSPOT_ACCESS_TOKEN=
HUBSPOT_ALLOW_WRITES=false
SALESFORCE_USERNAME=
SALESFORCE_PASSWORD=
SALESFORCE_SECURITY_TOKEN=
SALESFORCE_ALLOW_WRITES=false
SALESFORCE_DEFAULT_USER_ID=
WEBHOOK_HMAC_SECRET=
APOLLO_API_KEY=
SLACK_WEBHOOK_URL=
SANDBOX_MAX_WRITES=10
```

`APOLLO_API_KEY` is optional. If it is empty, enrichment stays on the mock waterfall. `SLACK_WEBHOOK_URL` is optional for the Python sandbox script. The n8n workflow uses an n8n Slack credential, not this file.

## HubSpot developer test account

1. Create a free HubSpot account, then create a developer test account from the HubSpot developer portal.
2. In the test account, create a private app.
3. Give it `crm.objects.contacts.read`, `crm.objects.contacts.write`, `crm.objects.companies.read`, and `crm.objects.companies.write`.
4. Create these custom contact properties, all single-line text unless noted: `cloud_provider`, `tech_team_size` (number), `bdr_owner`, `icp_score` (number), `email_verification`, `wardline_lead_status`.
5. Create one custom company property: `wardline_industry` (single-line text).
6. Copy the private app token into `HUBSPOT_ACCESS_TOKEN`. Leave `HUBSPOT_ALLOW_WRITES=false` until you are ready to write.

Screenshot placeholder: HubSpot private app scopes.

## Salesforce Developer Edition org

1. Sign up for a free Salesforce Developer Edition org.
2. Create these Account custom fields: `Company_Key__c` (text, external ID, unique), `Plan_Tier__c` (text), `Contract_Value__c` (number, 18 digits, 2 decimal places). For P1 follow-up Tasks, also create `Wardline_Signal_Key__c` on Task (text, external ID, unique).
3. Reset your security token from Settings if the org asks for one.
4. Put `SALESFORCE_USERNAME`, `SALESFORCE_PASSWORD`, and `SALESFORCE_SECURITY_TOKEN` in `.env`. Leave `SALESFORCE_ALLOW_WRITES=false` until you are ready to write.

Screenshot placeholder: Salesforce Account custom fields.

## Slack incoming webhook

1. Create a Slack test channel, for example `#wardline-sandbox-test`.
2. Create an incoming webhook for that channel.
3. Put the webhook URL in the n8n Slack credential, or in `SLACK_WEBHOOK_URL` if you later post from a local script.
4. Do not commit the webhook URL.

Screenshot placeholder: Slack test channel with the routed alert.

## Import the n8n workflow

1. Start the Wardline webhook service:

```bash
python3 scripts/run_webhook.py
```

2. In n8n, import `integrations/n8n/wardline-signal-router.json`.
3. Replace `REPLACE_WITH_WEBHOOK_HMAC_SECRET` with the same value as `WEBHOOK_HMAC_SECRET`.
4. Replace the Slack credential placeholder `Wardline Slack test channel` with your n8n Slack credential.
5. If n8n runs in Docker, change the HTTP node URL from `http://127.0.0.1:8080/webhooks/build2` to `http://host.docker.internal:8080/webhooks/build2`.
6. Activate the workflow. It listens at `/webhook/wardline-signup`.

The workflow expects the same HMAC-SHA256 signature as `scripts/send_signed_events.py`: the timestamp, a dot, then the raw JSON body. Headers are `X-Wardline-Timestamp` and `X-Wardline-Signature`.

Screenshot placeholder: imported n8n workflow.

## Commands

Build the synthetic pack first if this clone does not have it:

```bash
python3 -m pip install -r requirements.txt
python3 scripts/generate_synthetic_data.py --seed 42
python3 scripts/run_build1.py
python3 scripts/run_build2.py
python3 scripts/run_build3.py
python3 scripts/run_build4.py
```

Copy the example env file, then run the dry-run sandbox:

```bash
cp .env.example .env
python3 scripts/run_sandbox_demo.py
```

The default batch is 5 synthetic accounts. Dry run is the default. The write cap defaults to 10.

When you are ready to write to the test CRMs:

```bash
# Set HUBSPOT_ALLOW_WRITES=true and SALESFORCE_ALLOW_WRITES=true in .env first.
python3 scripts/run_sandbox_demo.py --apply
```

`--apply` records local approvals for the selected patches, then writes through the existing HubSpot and Salesforce connectors. Writes stop at the cap. If a key or write flag is missing, that CRM stays offline.

## What you should see

The dry run prints 5 account domains, a count of enriched rows, routed signals, and patch previews. CRM writes stay 0. The run log is `data/processed/sandbox_run_log.jsonl`. Emails in that log look like `***@example.com`. Tokens and passwords are not written.

A live `--apply` run writes only the selected accounts, up to 10 records. HubSpot companies and contacts use the synthetic buyer emails. Salesforce writes only the selected approved patches, and only the approved field. The Account must already exist. After each write, the connector reads the record back. If the live value no longer matches the approved before value, the patch is marked stale and is not written.

The n8n workflow accepts one signed test signup, posts it to the local Wardline intake, and posts owner, priority, and SLA to the Slack test channel.

Screenshot placeholder: sandbox dry-run terminal output.

Screenshot placeholder: HubSpot test account after a capped write.

Screenshot placeholder: Salesforce Developer Edition account after a capped write.

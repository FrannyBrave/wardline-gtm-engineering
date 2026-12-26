# Company Brief: Wardline

## 1. Company & Product
**Wardline** sells software that automatically finds and fixes security holes in a company's cloud servers to stop hackers from breaking in. They sell to mid-market SaaS and fintech companies (200–2,000 employees).
- **Size:** ~160 paying customers, 6 AEs, 3 BDRs, 3 CSMs, and 1 Demand Gen marketer (plus you as the first GTM Engineer).
- **Average Deal Size:** $42,000/year across three plans (Team $18k, Growth $42k, Enterprise $85k+).
- **Primary Buyer:** CISO, VP of Security, or Head of Cloud Infrastructure (with security engineers testing the product during trials).

## 2. The Stack
- **CRM:** **HubSpot** (used by Marketing and BDRs) + **Salesforce** (used by AEs and Finance). They are connected, but the two systems constantly disagree.
- **Enrichment & Outbound:** **Apollo** (reps manually pull contact lists), **Clay** (bought 6 months ago by an agency and left half-built), and **Instantly** (BDR cold email outreach).
- **Support & CS:** **Zendesk** (customer support and setup tickets) and **Intercom** (in-app chat dumping into a shared inbox nobody actively watches).
- **Billing & Data:** **Stripe** (handles monthly self-serve Team plans), **Snowflake** (tracks product usage like connected cloud servers, daily security scans, and Slack/Jira alerts), and **Looker** (company dashboards that are always 1–2 days behind). *Growth and Enterprise annual deals are invoiced manually outside Stripe.*
- **Odd One Out:** **"Marcus's Implementation Tracker"** — a 14-tab Google Sheet the Head of CS built in 2023 to track customer setup steps, deadlines, and hand-typed Red/Yellow/Green health notes. Plus, an outside security partner emails a weekly CSV of newly discovered risks to `secops@wardline.io`.

## 3. Founder Pain Points (Voice Memo Style)
- *"Our BDRs burn half of Monday pulling lists from Apollo, and half the emails bounce or go to some random IT helpdesk person instead of the CISO or Head of Security—and last week two reps pitched different branches of the exact same company."*
- *"We only find out a customer is unhappy when they reply to the renewal email saying they're canceling. Snowflake shows they stopped scanning half their cloud servers two months ago, Zendesk has 25 open setup tickets, and nobody connected the dots."*
- *"Marketing walks into Monday standup saying they brought in 340 qualified leads last month, Sales says they only got 65 real demos, and we waste 45 minutes arguing about HubSpot versus Salesforce instead of building pipeline."*
- *"Onboarding is supposed to take 5 days, it's dragging past three weeks, and I still can't tell whether a $60k customer is waiting on their IT team for server access, stuck on a Jira bug, or just sitting untouched in Marcus's spreadsheet."*
- *"When an engineer runs our free Cloud Security Check or starts a free trial, it sits untouched for three days because BDRs think AEs own it and AEs think Marketing is following up."*

## 4. Intentional Holes & Data Messiness
- **Missing fields:** About a third of Salesforce accounts are missing basic details like which cloud provider they use (AWS, GCP, or Azure), tech team size, or industry; ~25% of inbound signups use personal emails or have no job title.
- **Conflicting data:**
  - Duplicate companies show up under different websites or brand names (e.g., `acmehealth.com` vs. `acme-labs.io`).
  - Stripe and Salesforce disagree on plan tier and contract value for ~20% of customers (self-serve upgrades in Stripe don't update Salesforce, and Enterprise deals aren't in Stripe at all).
  - HubSpot and Salesforce keep overwriting each other's lead and account statuses.
- **Tools with no clean API:**
  - Marcus's Google Sheet has merged cells, messy dates (`"waiting on IT"`, `"TBD"`, `"10/4"`), and unstructured notes.
  - The outside security partner only emails weekly CSV attachments—there's no automated feed or API.
- **Unclear ownership:** Nobody has clear rules on who should follow up—or how fast—when someone runs the free security check, revisits the pricing page, or hits an upgrade trigger (like a Team customer connecting a 6th cloud server in Snowflake).

## 5. What "Fixed" Looks Like
*"If reps started every week with clean, deduplicated, verified security buyers instead of CSV chaos, high-intent product and trial signals hit the right owner in minutes, and CS got an early warning before an onboarding stalled or a customer stopped scanning their servers, I'd finally trust our numbers and sleep at night."*

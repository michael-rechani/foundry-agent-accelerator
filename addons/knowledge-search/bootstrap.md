# Prepare the sample index

The grant in [`DEPLOY.md`](DEPLOY.md) is scoped to one index, so the index has to
exist first. Nothing in this package creates it. An operator creates and loads
the dedicated index from the private network, and because it changes shared
Search data, a person approves each step that writes.

Use a small approved sample passage set (ten fictional policy passages with no
customer, personal, or health information). Your own production documents
cannot be added with this draft package until the add-on rollout is approved.

## Target flagship agents

This sample index is designed for opt-in, read-only policy and SOP retrieval on
hosted agents from the
[flagship agent lineup](../../docs/flagship-agent-lineup.md#the-four-core-flagship-agents):

- **`customer-support-escalation`** and **`purchasing-order-assistant`** are
  the primary opt-in candidates for cited policy, escalation-cap, and
  purchasing/bidding rule lookups.
- **`finance-contract-control`** may attach an approved billing or control
  policy index when explicitly scoped, while keeping `calculate_control_math`
  and payment/credit/exception decisions unchanged.
- **`document-intake`** stays retrieval-off by default so grounded Document &
  Policy Q&A and structured extraction remain strictly anchored in
  caller-supplied text with explicit blank (`null`) missing fields.

## Before you start

- Get approval for the sample set's version and digest, the index name
  (`lab-sample-policy-guidance` unless you choose another), and the temporary
  operator roles.
- Take a read-only inventory of the Search service first: its indexes, who owns
  each, and how each would be removed. Stop if anything is unexpected. See
  [Shared Search cautions](../../docs/knowledge-retrieval.md#shared-search-cautions).
- Run from the private network. The service has public network access and local
  (key) authentication off, so there's no other way in, and none should be
  added.

## Roles for the person loading the index

The person who loads the index needs **Search Service Contributor** and
**Search Index Data Contributor** on the Search service, only while loading.
Assign them to that person, never to the agent, and remove them afterward. Don't
use admin keys. The agent only ever gets **Search Index Data Reader** on the one
index, from the module.

## Steps

From the private network, with the temporary operator roles assigned:

1. Create the dedicated index (`lab-sample-policy-guidance` by default) using
   Microsoft Entra authentication over the private endpoint.
2. Upload the approved fictional sample passages and record the passage set's
   version and SHA-256 digest on the tracking issue.
3. Verify the document count and sample IDs with a read-only query, then remove
   the temporary operator roles.

Then continue with [`DEPLOY.md`](DEPLOY.md). The design, roles, and checks are
in [Knowledge retrieval](../../docs/knowledge-retrieval.md).

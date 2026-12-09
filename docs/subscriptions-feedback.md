# Subscription plans and feedback learning

## Billing setup

1. In Stripe Dashboard, create an active recurring Price for each paid plan.
2. In Owner Settings → Plans & billing, add the plan and enter its Stripe Price ID,
   amount, currency, and interval. Free plans have a zero amount and no Price ID.
3. Configure the Stripe API key and signed webhook secret in the API environment.
   The existing `/api/v1/webhooks/stripe` endpoint synchronizes checkout and
   subscription events.

Checkout stays on Stripe-hosted pages. Bhairav stores plan metadata and Stripe
subscription identifiers; it does not collect bank or card credentials.
Price IDs are checked against Stripe before checkout so displayed price details
cannot silently diverge from the charged recurring price.

Apply database changes with:

```sh
cd apps/api
uv run alembic upgrade head
```

## Feedback and training data

Feedback is accepted only for a saved conversation owned by the signed-in user.
Incognito chat does not submit feedback. Prompt, response, and edited-response
text are PII-sanitized before storage; the feedback tables use tenant RLS.

`scripts/self_improve.py` exports only positively rated, anonymized interactions
to `data/self_improvement_training.jsonl`. Add `--generate` to request text
variations using the configured OpenAI model. Add `--train` only when intentionally
running local MLX fine-tuning on a supported Mac with the `bhairav-ft` environment.
These options are explicit; no cron job, training run, or model deployment is
created automatically.

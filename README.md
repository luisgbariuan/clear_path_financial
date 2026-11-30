# ClearPath Compliance Review

A marketing compliance reviewer for ClearPath Financial (fictional). It checks
campaign copy for personal loans, credit cards, and mortgage prequalification
against approved offers and advertising rules. A human reviewer makes the final
decision.

> **Status:** Stage 2 (deterministic checks on fixed claims). Architecture,
> assumptions, and results will be documented here as stages land.

## Links

- Deployed app: https://clearpathfinancial-b2prxkvvwgowldvqfat69u.streamlit.app/ (password-protected)
- Repository: https://github.com/luisgbariuan/clear_path_financial

## Project layout

| Path | What it holds |
|---|---|
| `streamlit_app.py` | App entry point (password-gated) |
| `clearpath/models.py` | Typed data contract: assets, offers, policy rules, extracted claims |
| `clearpath/catalog.py` | Loads the YAML data; picks the offer version in effect on a campaign date |
| `clearpath/checks.py` | `review()` and the three deterministic checks: A value, B scope, C companion disclosure |
| `clearpath/suggestions.py` | Revision templates built from offer facts, and the combined revision request |
| `data/offers.yaml` | Synthetic ClearPath offer facts, versioned by date |
| `data/policies.yaml` | Policy list: 3 regulatory rules (simplified from real law) and 2 internal ClearPath rules (synthetic), with each rule's scope/disclosure spec |
| `data/claim_fields.yaml` | Which offer fact each kind of claim is compared against |
| `docs/sources.md` | For each rule: the provision, link, access date, and what is and isn't encoded |
| `tests/scenarios.yaml` | Acceptance scenarios: asset + hand-written claims + expected results |
| `tests/` | Pytest suite |

## How a review works (Stage 2)

```
asset + claims ──► resolve offer version by campaign date ──► for each claim:
                     (or "needs info")                          rules_for(product, claim type)
                                                                  └─ run each rule's checks
                                                                       A value / B scope / C disclosure
                ──► dedupe ──► sort (findings → needs evidence → no issue; regulatory first)
```

Each result is one of the three outcomes: **finding**, **no issue on this
check**, or **needs evidence**. Needs evidence carries a request type:
missing material, substantiation, placement, offer info, or clarification.
Results cite the offer field compared (e.g. `CARD-MAIN v1 · promos[intro-purchases].applies_to`),
the expected fact, and a suggested revision built from offer facts. A claim
that no rule covers still gets a result through the fallback rule.

## Local setup

Requires Python 3.12.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # then edit values
streamlit run streamlit_app.py
pytest
```

## Configuration

Secrets are read from `.streamlit/secrets.toml` locally (git-ignored), or from
the app's **Secrets** settings on Streamlit Community Cloud. Credentials never
go in version control.

| Name | Purpose |
|---|---|
| `APP_PASSWORD` | Shared password that gates the whole app. If it's unset, the app stays locked. |
| `ANTHROPIC_API_KEY` | Server-side key for claim extraction (from Stage 3). |

## Deploy (Streamlit Community Cloud)

1. Go to share.streamlit.io, select **Create app**, and pick this repo, branch
   `main`, with main file `streamlit_app.py`.
2. Under **Advanced settings**, choose Python **3.12** and paste the secrets
   above in TOML format.
3. Deploy. Open the URL in a private window, check that the password prompt
   appears, then sign in and confirm the deployment check.

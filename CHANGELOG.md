# Changelog

## 0.2.0

- **Prompt cache check.** `hermes ariadne cache` finds the model call where a session stops
  reusing its prompt cache and says what changed (tool list or schema, system prompt, an
  earlier message) and how much of the prompt is sent again uncached. The upgrade check
  reports cache breaks that only the new Hermes adds, and Desktop marks them on each recording.
- **Find the commit.** After an upgrade check flags a session, `hermes ariadne find-commit`
  (or `upgrade-check --find-commit`, or the button in Desktop) searches Hermes's history
  between your version and the new one and names the commit that changed it.
- **Faster replays.** The warm-up a replay needs is kept and reused, so most replays start
  Hermes once instead of twice (about 11 s to 5.5 s per session here).
- Fixed: changed model calls showed as `model call #None` in `compare` and `upgrade-check`.
- Fixed: on Anthropic sessions the date, host and skills list in the system prompt were
  reported as drift.
- The upgrade check builds the new Hermes with the Python its dependencies need, and retries
  a dropped download once.

## 0.1.0

First release, for the Hermes Agent Plugin Hackathon.

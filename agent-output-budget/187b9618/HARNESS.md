# Harness note for the captures under `187b9618`

These captures were taken on 2026-12-18 (UTC) on the checkout at commit
`187b96184bfa03bf5a97b4b98ddea9b276dd5921`, with the harness of this branch
plus two one-line additions that this head commit requires.

On this head a service saved as Self-hosted receives the larger output budget
only when its record carries the explicit opt-in `selfHostedOptIn: true`; a
record without it keeps `max_tokens: 8192` and the 180 s wait. The harness of
this branch saves the model service as Self-hosted only, which on this head
would capture the smaller budget.

`capture.mjs`, directly after `connectionType: "self_hosted",`:

    selfHostedOptIn: true,

`gateway_probe.py`, in the request config of `run_probe`:

    "connectionType": "self_hosted", "selfHostedOptIn": True, "protocol": "openai"

`capture.sh` and `mock_model_server.py` are unchanged. The two additions were
not written into the harness files of this branch, because the earlier labels
were captured on commits that do not know the field. The source of the
checkout under test was not modified; `environment.json` records
`treeClean: true`.

What was captured: the three budget modes in both interface languages, the
Stop capture in both interface languages, and the four gateway probes.

# What can go wrong on the desktop?

MERIT assumes you control the computer. Treat its journal, backups, exports and model context as private. Text from an import, a web page or another model can contain instructions you never approved.

| Failure | Where to check | What the check can miss |
| --- | --- | --- |
| A model sees another chat's history | [Room membership](test_rooms.py) and [workspace tests](test_workspace.py) check recipients, receipts, message boundaries and revisions. | Someone can copy the text into a new prompt. |
| A reply asks the app to take action | [Council tests](test_council.py) check what each reviewer sees. Render replies as text and require fresh approval for actions. | A native client can have its own tools, hooks and retention rules. |
| Retrying sends the same request twice | [Recovery tests](test_review_recovery.py) check that MERIT reserves a slot and preserves uncertain outcomes. | A provider can finish before MERIT saves the receipt. |
| Two sends spend the same budget | [Budget tests](test_budget.py) check that MERIT reserves the estimate in the send transaction. | Actual prices and agent tool costs can exceed the estimate. |
| A damaged backup passes a restore check | [check_copy](operations.py) verifies database references and reconstructs the original review requests. | Someone who can rewrite the entire database can replace local checksums too. |
| A sensor reports two values for the same sample | [Telemetry tests](test_telemetry.py) check duplicates and keep a limited number of conflicting readings for review. | Tests simulate sender identity. The transport still needs authentication and rate limits. |
| A private file ends up in Git | [Release checks](../SECURITY.md) cover the file list, staged contents, history and release archive review. | A scanner can miss a new credential format or an ordinary sentence containing private details. |
| A dashboard looks healthy despite a skipped delivery | Look for missing attempts, quarantined records, partial coverage and skipped deliveries across the whole run. | A local snapshot can be out of date. An offline test can't confirm that a broker delivered a message. |

## Where these checks stop

A compromised OS, privileged malware, physical access and a malicious provider fall outside this model. Hosting MERIT would require a separate review of user identity, tenant separation, uploads, network exposure, billing, deletion, accessibility and incident response.

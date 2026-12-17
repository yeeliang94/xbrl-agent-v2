# Filing guidance implementation plan

The proposed screens are in [the HTML prototype](../prototypes/filing-guidance.html). Sample data stays in the prototype. Reloading discards edits.

## Decisions for approval

Keep the existing guidance editor and version history. Show the firm's conventions in Settings, with editing and restoration for administrators. Offer the approved cash convention on new installations. Preserve all existing guidance, including deliberately empty lists. Let an administrator preview and save the default explicitly.

At setup show the firm conventions, the confirmed company's instructions and one space for instructions unique to this filing. Make it clear which edits will carry forward. Never transfer a suggested company's guidance to another company if the user changes the name.

Freeze guidance at setup confirmation, when the company is known. The run view shows the exact saved text. An accepted review suggestion changes future filings. A current correction remains part of the review round.

## Build order

1. Extend the existing guidance store and setup contract. Store the company identity, applicable versions and filing text together in the setup transaction. Reject stale edits with a clear explanation. Keep prior runs' historical records intact. Mark unavailable historical text honestly.
2. Use the saved instructions for figures, notes, reports and review, including retries and resumed work. The Reader identifies the source before confirmation. Keep page transcription and workbook inspection independent of classification preferences.
3. Apply filing requirements and document evidence first. Resolve permissible choices by filing, then company, then firm. Flag conflicts that evidence cannot resolve. Preserve existing tool protections and scope questions. Include confirmed periods, accounting policy placement and applicable prior placement in the review packet.
4. Connect the approved screens. Keep the existing company access checks. Label future changes and show the guidance used in the run export. Separate the source rule for scans from native documents. Preserve protected prior values and flag mapping conflicts.
5. Test first filings, changed companies, conflicting guidance, empty lists, restored defaults, permissions, simultaneous edits, retries and review after settings change. Check a run with and without a prior workbook. Verify the browser states and alignment, server suite, web suite and build. Check affected workbook outputs and complete the required independent review.

Keep model comparisons separate. Use the current Luna settings for the baseline. No model routing changes are needed for guidance.

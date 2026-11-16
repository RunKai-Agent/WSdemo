// Current preservation contract is covered by the authenticated overview regression.
process.env.OVERVIEW_BASELINE_ROOT ||= process.env.PRESERVE_BASELINE_ROOT;
await import('./verify-user-overview.mjs');

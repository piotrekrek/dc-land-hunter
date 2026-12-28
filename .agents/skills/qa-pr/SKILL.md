---
name: qa-pr
description: Independently test a DC Land Hunter pull request or branch and report a verdict in Polish. Use when asked for QA, weryfikacja or testing of a change. Not for writing or fixing code.
---

# QA of a pull request

Goal: find out whether the change does what it says, without trusting the author's summary. Do not edit, push, merge or deploy.

1. **Scope.** Read the PR description, the diff against `origin/main` and the matching part of `docs/PLAN.md` or
   `docs/STATUS.md`. Write down the claims the PR makes, each as something you can check. No description: take the
   claims from the diff and say so.
2. **Review.** Apply "Code Review Rules" from the root `AGENTS.md`, and from `web/AGENTS.md` for changes under `web/`.
3. **Automatic checks.** Run the checks from `AGENTS.md` for the parts that changed. Note what was skipped and why. If
   a check fails, run it on `origin/main` too, to tell a new failure from an old one.
4. **Behaviour.** Try each claim, then one case the author may have missed: empty data, missing source, very long name,
   wrong input, repeated click.
   - Run the app locally only (`docs/RUNBOOK.md`, "Run the whole stack"). The local database starts empty; say which
     claims could not be checked for lack of data.
   - For a UI change look at 320, 390, 768 and 1440 px, in both themes, and attach screenshots.
   - If you cannot run the app here (no Docker, no network), say so. Reading the code is not a test.
5. **Report in Polish**, in this order:
   - **Werdykt:** `Można scalać`, `Do poprawy` or `Nie udało się sprawdzić`, with one sentence why.
   - **Błędy**, most serious first: what happens, how to repeat it, what was expected, `file:line`.
   - **Sprawdzone:** each claim with how it was checked and the result.
   - **Niesprawdzone:** what is left and why.

`Można scalać` needs every claim checked or listed under "Niesprawdzone", and no open error that reaches a user, the
data or production.

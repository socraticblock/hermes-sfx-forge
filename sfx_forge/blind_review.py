"""Accessible blind comparison controls for the self-contained review page."""

from html import escape
import re


_CHOICES = {"keep-current", "prefer-candidate", "neither"}


def blind_controls(comparison):
    """Render a comparison without displaying take identities before a choice is recorded."""
    order = comparison["order"]
    pair = comparison["pair_sha256"]
    if order not in (["reference", "candidate"], ["candidate", "reference"]) or not (
        isinstance(pair, str) and re.fullmatch(r"[0-9a-f]{64}", pair)
    ):
        raise ValueError("invalid blind comparison")
    decision = comparison.get("decision") or {}
    choice = decision.get("choice")
    has_candidate = comparison.get("candidate_available", True)
    if choice not in _CHOICES or (choice == "prefer-candidate" and not has_candidate):
        choice = ""
    reason = escape(decision.get("reason") or "") if choice else ""
    tracks = " ".join(
        f'<button type="button" data-track="version-{i}.wav" aria-pressed="{str(i == 1).lower()}">'
        f'Version {i}</button>'
        for i in range(1, 3)
    )
    picks = " ".join(
        f'<button type="button" data-pick="{i}" aria-pressed="false"'
        f'{" disabled" if order[i - 1] == "candidate" and not has_candidate else ""}>Choose version {i}</button>'
        for i in range(1, 3)
    )
    note = '<p>Only one version is available to keep.</p>' if not has_candidate else ""
    job = comparison.get("review_note")
    job_line = f'<p><strong>Listen for:</strong> {escape(job)}</p>' if job else ""
    return f"""
<section id="blind-review" aria-labelledby="blind-heading" data-pair="{pair}" data-saved="{choice}">
<h2 id="blind-heading">Blind listening comparison</h2>
<p>Switch versions at the same point. Choose which one does the job better, or neither.</p>
{job_line}
<div role="group" aria-label="Versions to listen to">{tracks}</div>
<p><label for="blind-reason">Reason (optional)</label><br>
<textarea id="blind-reason" rows="2" maxlength="240">{reason}</textarea></p>
<div role="group" aria-label="Listening choice">
{picks}
<button type="button" data-pick="neither" aria-pressed="false">Neither</button>
</div>
{note}
<p id="blind-result" role="status"></p>
<button type="button" id="blind-download" disabled>Record choice as JSON</button>
<p><small>A choice records what you heard. It does not approve, install, or change a sound.</small></p>
</section>"""


BLIND_SCRIPT = r"""
(() => {
  const panel = document.getElementById("blind-review");
  if (!panel) return;
  const versions = Array.from(panel.querySelectorAll("[data-track]"));
  const picks = Array.from(panel.querySelectorAll("[data-pick]"));
  const locked = new Set(picks.filter(button => button.disabled).map(button => button.dataset.pick));
  const result = panel.querySelector("#blind-result");
  const download = panel.querySelector("#blind-download");
  const reason = panel.querySelector("#blind-reason");
  const meanings = {
    "keep-current": "Keep current",
    "prefer-candidate": "Prefer candidate",
    "neither": "Neither"
  };
  const pair = panel.dataset.pair || "";
  const firstIsReference = parseInt(pair.charAt(0), 16) % 2 === 0;
  const order = firstIsReference ? ["reference", "candidate"] : ["candidate", "reference"];
  const identity = i => order[i] === "reference" ? "current sound" : "candidate";
  const choiceFor = pick => pick === "neither" ? "neither"
    : pick === "1" ? (order[0] === "reference" ? "keep-current" : "prefer-candidate")
    : (order[1] === "reference" ? "keep-current" : "prefer-candidate");
  let choice = panel.dataset.saved;
  let selected = "";
  let recorded = Boolean(choice);
  function show(reveal) {
    for (const button of picks) {
      const pick = button.dataset.pick;
      button.setAttribute("aria-pressed", String(Boolean(choice) && choiceFor(pick) === choice));
      button.disabled = reveal || locked.has(pick);
    }
    if (!choice) { result.textContent = ""; download.disabled = true; return; }
    download.disabled = false;
    if (reveal) {
      const labels = versions.map((_, i) => "Version " + (i + 1) + ": " + identity(i));
      result.textContent = "Recorded choice: " + meanings[choice] + ". " + labels.join(". ") + ".";
    } else {
      result.textContent = (selected === "neither" ? "Neither" : "Version " + selected) +
        " selected. Record the choice file to reveal the answer.";
    }
  }
  if (recorded) {
    selected = choice === "neither" ? "neither" : (choiceFor("1") === choice ? "1" : "2");
    show(true);
  }
  for (const button of picks) {
    button.addEventListener("click", () => {
      if (recorded) return;
      selected = button.dataset.pick;
      choice = choiceFor(selected);
      show(false);
    });
  }
  download.addEventListener("click", () => {
    if (!choice) return;
    const receipt = {format: "sfx-studio-comparison-choice-v1", pair_sha256: panel.dataset.pair, choice};
    const note = reason.value.trim();
    if (note) receipt.reason = note;
    const href = URL.createObjectURL(new Blob([JSON.stringify(receipt, null, 2) + "\n"], {type: "application/json"}));
    const link = document.createElement("a");
    link.href = href;
    link.download = "comparison-choice.json";
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(href), 30000);
    recorded = true;
    show(true);
  });
})();
"""

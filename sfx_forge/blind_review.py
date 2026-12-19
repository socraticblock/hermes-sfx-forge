"""Accessible blind comparison controls for the self-contained review page."""

from html import escape
import re


_CHOICES = {"keep-current", "prefer-candidate", "neither"}


def blind_controls(comparison):
    """Render a comparison without displaying take identities before a choice."""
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
    files = {"reference": "reference.wav", "candidate": "preview.wav"}
    tracks = " ".join(
        f'<button type="button" data-track="{files[track]}" aria-pressed="{str(i == 1).lower()}">'
        f'Version {i}</button>'
        for i, track in enumerate(order, start=1)
    )
    picks = " ".join(
        f'<button type="button" data-pick="{i}" aria-pressed="false"'
        f'{" disabled" if track == "candidate" and not has_candidate else ""}>Choose version {i}</button>'
        for i, track in enumerate(order, start=1)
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
<button type="button" id="blind-download" disabled>Download choice JSON</button>
<p><small>A choice records what you heard. It does not approve, install, or change a sound.</small></p>
</section>"""


BLIND_SCRIPT = r"""
(() => {
  const panel = document.getElementById("blind-review");
  if (!panel) return;
  const versions = Array.from(panel.querySelectorAll("[data-track]"));
  const picks = Array.from(panel.querySelectorAll("[data-pick]"));
  const result = panel.querySelector("#blind-result");
  const download = panel.querySelector("#blind-download");
  const reason = panel.querySelector("#blind-reason");
  const meanings = {
    "keep-current": "Keep current",
    "prefer-candidate": "Prefer candidate",
    "neither": "Neither"
  };
  const choiceFor = pick => pick === "neither" ? "neither"
    : versions[Number(pick) - 1].dataset.track === "reference.wav" ? "keep-current" : "prefer-candidate";
  let choice = panel.dataset.saved;
  function show(saved) {
    for (const button of picks) {
      button.setAttribute("aria-pressed", String(choiceFor(button.dataset.pick) === choice));
    }
    const identities = versions.map((button, i) =>
      "Version " + (i + 1) + ": " + (button.dataset.track === "reference.wav" ? "current sound" : "candidate")
    );
    result.textContent = (saved ? "Saved choice: " : "Choice: ") + meanings[choice] + ". " + identities.join(". ") + ".";
    download.disabled = false;
  }
  if (choice) show(true);
  for (const button of picks) {
    button.addEventListener("click", () => {
      choice = choiceFor(button.dataset.pick);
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
  });
})();
"""

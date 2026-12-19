"""Self-contained printable HTML report export with XSS-safe escaping (FR-33)."""

from __future__ import annotations

import html
from pathlib import Path

from interview_companion.models import CRITERIA, SessionResult


def _esc(val: object) -> str:
    return html.escape(str(val or ""), quote=True)


def render_html_report(result: SessionResult) -> str:
    cal = result.calibration
    cal_html = ""
    if cal.count > 0:
        cal_html = (
            f"<div class='card'><h3>Human vs AI Agreement (n={cal.count})</h3>"
            f"<p>MAE: <strong>{cal.mae:.2f}</strong> | "
            f"Within 1 pt: <strong>{cal.within_one_pct:.1f}%</strong> | "
            f"Pearson r: <strong>{cal.pearson_r if cal.pearson_r is not None else 'n/a'}</strong></p></div>"
        )

    sec_items = "".join(
        f"<li><strong>{_esc(sec)}:</strong> {avg:.2f}/5</li>"
        for sec, avg in result.debrief.section_averages.items()
    )

    cards = []
    for ans in result.answers:
        rows = []
        for c in CRITERIA:
            cs = ans.scores.get(c)
            if not cs:
                continue
            flag = (
                " <span class='flag'>[no/unverified evidence]</span>" if cs.evidence_flagged else ""
            )
            rows.append(
                f"<tr><td>{_esc(c.replace('_', ' ').title())}</td>"
                f"<td><strong>{cs.score}/5</strong></td>"
                f"<td>{_esc(cs.evidence)}{flag}</td>"
                f"<td>{_esc(cs.comment)}</td></tr>"
            )
        inj = (
            f"<div class='warn'>Prompt-injection flag: {_esc(ans.injection_note)}</div>"
            if ans.injection_detected
            else ""
        )
        score_label = (
            f"{ans.answer_score:.2f}/5 (wb: {ans.workbook_score})"
            if ans.answer_score is not None
            else "Unscored"
        )
        cards.append(
            f"<section class='card'>"
            f"<h2>#{ans.exchange_id} {_esc(ans.qid or 'Unmatched')} — {_esc(ans.section)} "
            f"<span class='score'>{score_label}</span></h2>"
            f"<p><strong>Q:</strong> {_esc(ans.question_text)}</p>"
            f"<p class='meta'>Delivery: {ans.metrics.words} words · {ans.metrics.wpm:.0f} WPM · "
            f"{ans.metrics.fillers} fillers · longest pause {ans.metrics.longest_pause_s:.1f}s · "
            f"{ans.metrics.numbers_mentioned} numbers</p>"
            f"{inj}"
            f"<table><thead><tr><th>Criterion</th><th>Score</th><th>Evidence</th><th>Comment</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table>"
            f"<p><strong>Strengths:</strong> {_esc('; '.join(ans.strengths))}</p>"
            f"<p><strong>Improvements:</strong> {_esc('; '.join(ans.improvements))}</p>"
            f"<p><strong>Follow-up:</strong> {_esc(ans.follow_up_question)}</p>"
            f"</section>"
        )

    strengths_li = "".join(f"<li>{_esc(x)}</li>" for x in result.debrief.strengths)
    gaps_li = "".join(f"<li>{_esc(x)}</li>" for x in result.debrief.gaps)
    next_li = "".join(f"<li>{_esc(x)}</li>" for x in result.debrief.next_steps)

    overall = f"{result.interview_score:.2f}/5" if result.interview_score is not None else "N/A"
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Interview Report — {_esc(result.session_id)}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 24px auto; max-width: 960px; color: #18181b; line-height: 1.45; }}
  .disclaimer {{ background: #fef3c7; border: 1px solid #f59e0b; padding: 10px 14px; border-radius: 6px; margin-bottom: 16px; font-size: 0.92rem; }}
  .card {{ border: 1px solid #e4e4e7; border-radius: 8px; padding: 16px; margin-bottom: 16px; break-inside: avoid; }}
  .score {{ float: right; color: #1d4ed8; font-size: 1rem; }}
  .meta {{ color: #52525b; font-size: 0.9rem; }}
  .flag {{ color: #b45309; font-weight: 600; font-size: 0.85rem; }}
  .warn {{ background: #fee2e2; border: 1px solid #ef4444; padding: 8px; border-radius: 6px; margin: 8px 0; }}
  table {{ width: 100%; border-collapse: collapse; margin: 10px 0; font-size: 0.9rem; }}
  th, td {{ border: 1px solid #e4e4e7; padding: 6px 8px; text-align: left; vertical-align: top; }}
  th {{ background: #f4f4f5; }}
  @media print {{ body {{ margin: 0; max-width: none; }} }}
</style>
</head>
<body>
  <h1>Mock Interview Report <span class="score">{overall}</span></h1>
  <p class="meta">Session: {_esc(result.session_id)} · Generated: {_esc(result.generated_at)} · Est. cost: ${result.estimated_cost_usd:.4f}</p>
  <div class="disclaimer">{_esc(result.disclaimer)}</div>
  {cal_html}
  <div class="card">
    <h2>Debrief</h2>
    <p><strong>{_esc(result.debrief.headline)}</strong></p>
    <ul>{sec_items}</ul>
    <p><strong>Strengths:</strong></p><ul>{strengths_li}</ul>
    <p><strong>Gaps:</strong></p><ul>{gaps_li}</ul>
    <p><strong>Next steps:</strong></p><ul>{next_li}</ul>
  </div>
  {"".join(cards)}
</body>
</html>
"""


def export_html_report(result: SessionResult, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(render_html_report(result), encoding="utf-8")
    return output_path

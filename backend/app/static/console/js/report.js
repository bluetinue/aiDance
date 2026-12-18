// 13-07 改进报告渲染：总分、四维雷达图、分项、问题动作明细、改进建议
import { badge, esc } from "./ui.js";

export function drawRadar(canvas, dims) {
  const dpr = window.devicePixelRatio || 1;
  const size = canvas.clientWidth || 260;
  canvas.width = size * dpr;
  canvas.height = size * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  const cx = size / 2;
  const cy = size / 2;
  const radius = size / 2 - 42;
  const n = dims.length;
  const angle = (i) => -Math.PI / 2 + (i * 2 * Math.PI) / n;
  ctx.strokeStyle = "rgba(148,163,184,0.35)";
  ctx.lineWidth = 1;
  for (let ring = 1; ring <= 4; ring += 1) {
    ctx.beginPath();
    for (let i = 0; i <= n; i += 1) {
      const a = angle(i % n);
      const r = (radius * ring) / 4;
      const x = cx + r * Math.cos(a);
      const y = cy + r * Math.sin(a);
      i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
    }
    ctx.stroke();
  }
  dims.forEach((_, i) => {
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.lineTo(cx + radius * Math.cos(angle(i)), cy + radius * Math.sin(angle(i)));
    ctx.stroke();
  });
  ctx.beginPath();
  dims.forEach((d, i) => {
    const r = (radius * Math.max(0, Math.min(100, d.score))) / 100;
    const x = cx + r * Math.cos(angle(i));
    const y = cy + r * Math.sin(angle(i));
    i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
  });
  ctx.closePath();
  ctx.fillStyle = "rgba(99,102,241,0.28)";
  ctx.strokeStyle = "#818cf8";
  ctx.lineWidth = 2;
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = "#cbd5e1";
  ctx.font = "12px -apple-system, 'PingFang SC', sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  dims.forEach((d, i) => {
    const a = angle(i);
    const x = cx + (radius + 24) * Math.cos(a);
    const y = cy + (radius + 18) * Math.sin(a);
    ctx.fillText(`${d.name} ${d.score}`, x, y);
  });
}

export function reportHtml(r) {
  const dims = r.dimensions
    .map(
      (d) => `<li><div class="dim-head"><b>${esc(d.name)}</b><span class="muted">权重 ${Math.round(d.weight * 100)}%</span>
        <strong>${d.score}</strong></div><div class="progress thin"><div class="bar" style="width:${d.score}%"></div></div>
        <p class="muted">${esc(d.comment)}</p></li>`
    )
    .join("");
  const problems = r.problems.length
    ? `<table class="table"><thead><tr><th>时间</th><th>部位</th><th>类型</th><th>严重程度</th><th>问题描述</th><th>改进建议</th></tr></thead><tbody>${r.problems
        .map(
          (p) => `<tr><td class="mono">${esc(p.time)}</td><td>${esc(p.part)}</td><td>${esc(p.problem_type_label)}</td>
            <td>${badge(p.severity_label)}</td><td>${esc(p.description)}</td><td>${esc(p.suggestion)}</td></tr>`
        )
        .join("")}</tbody></table>`
    : `<p class="muted">未发现明显问题动作</p>`;
  return `<div class="report">
    <section class="report-hero card">
      <div>
        <p class="muted">${esc(r.course_name)} · 任务 ${esc(r.task_name)}</p>
        <div class="tags"><span class="tag">${esc(r.task_type)}</span><span class="tag">${esc(r.difficulty)}</span>
          <span class="tag">提交于 ${esc(r.submitted_at)}</span><span class="tag">引擎 ${esc(r.engine)}</span></div>
        <div class="score-big">${r.total_score}<small>分</small></div>
        <div class="kv"><span>有效动作完成度</span><b>${r.completion_percent}%</b></div>
        <div class="kv"><span>采样帧数</span><b>${r.sample_frames}</b></div>
      </div>
      <canvas class="radar" width="280" height="280"></canvas>
    </section>
    <section class="card"><h4>分项得分</h4><ul class="dims">${dims}</ul></section>
    <section class="card"><h4>问题动作明细</h4>${problems}</section>
    <section class="card"><h4>改进建议</h4><ol class="suggestions">${r.suggestions
      .map((s) => `<li>${esc(s)}</li>`)
      .join("")}</ol></section>
  </div>`;
}

export function mountReport(container, r) {
  container.innerHTML = reportHtml(r);
  drawRadar(container.querySelector(".radar"), r.dimensions);
}

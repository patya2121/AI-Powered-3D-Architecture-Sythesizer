export function renderMetricsDashboard(result) {
  const m = result.metrics;
  const t = m.timings;

  document.getElementById('m-geom').textContent = `${m.geometric_accuracy_score}%`;
  document.getElementById('m-fid').textContent = `${m.rendering_fidelity_score}%`;
  document.getElementById('m-use').textContent = `${m.walkthrough_usability_score}%`;
  document.getElementById('m-speed').textContent = `${t.speedup_factor}×`;

  const stages = [
    ['Layout Parsing', t.parsing_ms],
    ['Scene Graph Build', t.scene_graph_ms],
    ['3D Geometry + 3DGS', t.geometry_ms],
    ['PBR Material Synth', t.pbr_ms],
    ['GLB/GLTF/OBJ/PLY Export', t.export_ms],
  ];
  const maxMs = Math.max(...stages.map((s) => s[1]), 1);
  const barsEl = document.getElementById('timing-bars');
  barsEl.innerHTML = stages
    .map(
      ([label, ms]) => `
      <div class="tbar-row">
        <div class="tbar-head"><span>${label}</span><strong>${ms.toFixed(1)} ms</strong></div>
        <div class="tbar-track"><div class="tbar-fill" style="width:${Math.max(4, (ms / maxMs) * 100)}%"></div></div>
      </div>`
    )
    .join('') + `<p class="muted" style="margin-top:6px;">Total: <strong>${(t.total_ms / 1000).toFixed(2)}s</strong> vs Manual CAD baseline (${t.manual_cad_baseline_minutes} min)</p>`;

  document.getElementById('d-ortho').textContent = `${m.wall_orthogonality_pct}%`;
  document.getElementById('d-cov').textContent = `${m.room_coverage_pct}%`;
  document.getElementById('d-coll').textContent = `${m.collision_free_pct}%`;
  document.getElementById('d-pbr').textContent = `${m.pbr_channel_coverage_pct}% (4 maps)`;
  document.getElementById('d-splats').textContent = `${result.gaussian_splat.splat_count.toLocaleString()} pts`;
  document.getElementById('d-tris').textContent = `${m.triangle_count.toLocaleString()} / ${m.vertex_count.toLocaleString()}`;
  document.getElementById('d-xr').textContent = `${m.estimated_draw_calls} · ${m.webxr_ready ? 'WebXR Ready' : 'Heavy'}`;
  document.getElementById('d-nav').textContent = `${m.navigable_floor_pct}%`;
}

export function renderSceneGraphInspector(result, { onFocusRoom, onMutateFurniture }) {
  const sg = result.scene_graph;
  document.getElementById('sg-room-count').textContent = sg.rooms.length;
  document.getElementById('sg-furn-count').textContent = sg.furniture.length;

  const roomsEl = document.getElementById('sg-rooms');
  roomsEl.innerHTML = '';
  for (const r of sg.rooms) {
    const li = document.createElement('li');
    li.className = 'sg-item clickable';
    li.innerHTML = `<div><strong>${r.name}</strong><div class="muted">${r.room_type} · ${r.floor_material}</div></div><span>${r.area_sqm.toFixed(1)} m²</span>`;
    li.addEventListener('click', () => onFocusRoom(r));
    roomsEl.appendChild(li);
  }

  const furnEl = document.getElementById('sg-furniture');
  furnEl.innerHTML = '';
  sg.furniture.forEach((f, idx) => {
    const li = document.createElement('li');
    li.className = 'sg-item';
    li.innerHTML = `
      <div>
        <strong>${f.name}</strong>
        <div class="muted">(${f.position[0].toFixed(1)}, ${f.position[2].toFixed(1)}) · ${f.rotation_y_deg}° · ${f.asset_source}</div>
      </div>
      <div class="furn-actions">
        <button type="button" data-act="left" title="Move -X">←</button>
        <button type="button" data-act="right" title="Move +X">→</button>
        <button type="button" data-act="rot" title="Rotate 45°">↻</button>
      </div>
    `;
    li.querySelector('[data-act="left"]').addEventListener('click', () => onMutateFurniture(idx, -0.35, 0, 0));
    li.querySelector('[data-act="right"]').addEventListener('click', () => onMutateFurniture(idx, 0.35, 0, 0));
    li.querySelector('[data-act="rot"]').addEventListener('click', () => onMutateFurniture(idx, 0, 0, 45));
    furnEl.appendChild(li);
  });

  const notesEl = document.getElementById('sg-notes');
  const allNotes = [
    `Parser backend: ${sg.parser_backend}`,
    ...(sg.notes || []),
    ...(result.gaussian_splat?.validation_notes || []),
  ];
  notesEl.innerHTML = allNotes.map((n) => `<li class="sg-item">${n}</li>`).join('');
}

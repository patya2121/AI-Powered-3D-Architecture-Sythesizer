export function render2DPlan(canvas, result, { selectedRoomId = null, selectedFurnitureId = null, selectedWallId = null, activeRoomEdit = null, draft = null } = {}) {
  const ctx = canvas.getContext('2d');
  const rect = canvas.parentElement.getBoundingClientRect();
  canvas.width = Math.max(600, Math.floor(rect.width));
  canvas.height = Math.max(480, Math.floor(rect.height));

  ctx.fillStyle = '#0d1320';
  ctx.fillRect(0, 0, canvas.width, canvas.height);

  if (!result?.scene_graph) return;
  const sg = result.scene_graph;
  const [bw, bd] = sg.bounds_meters || [13, 12];
  const pad = 56;
  const scale = Math.min((canvas.width - pad * 2) / (bw + 4), (canvas.height - pad * 2) / (bd + 4));
  const ox = (canvas.width - (bw + 4) * scale) * 0.5 + 2 * scale;
  const oy = (canvas.height - (bd + 4) * scale) * 0.5 + 2 * scale;

  const toX = (x) => ox + x * scale;
  const toY = (y) => oy + y * scale;

  // Room fills
  for (const room of sg.rooms || []) {
    if (!room.polygon?.length) continue;
    ctx.beginPath();
    room.polygon.forEach((p, idx) => {
      if (idx === 0) ctx.moveTo(toX(p.x), toY(p.y));
      else ctx.lineTo(toX(p.x), toY(p.y));
    });
    ctx.closePath();
    ctx.fillStyle = (room.color_hint || '#e8dcc4') + '44';
    ctx.fill();
    ctx.strokeStyle = 'rgba(148, 163, 184, 0.35)';
    ctx.lineWidth = 1;
    ctx.stroke();

    ctx.fillStyle = '#e2e8f0';
    ctx.font = '600 12px Inter, sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText(room.name, toX(room.center.x), toY(room.center.y) - 4);
    ctx.fillStyle = '#94a3b8';
    ctx.font = '10px Inter, sans-serif';
    ctx.fillText(`${room.area_sqm.toFixed(1)} m²`, toX(room.center.x), toY(room.center.y) + 11);
  }

  // Furniture footprints
  for (const f of sg.furniture || []) {
    const fw = f.size[0] * scale;
    const fd = f.size[2] * scale;
    const cx = toX(f.position[0]);
    const cy = toY(f.position[2]);
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate((-(f.rotation_y_deg || 0) * Math.PI) / 180);
    const isSelectedFurn = f.id === selectedFurnitureId;
    ctx.fillStyle = isSelectedFurn
      ? 'rgba(83, 226, 194, 0.45)'
      : (f.category === 'glass_partition' ? 'rgba(125, 211, 252, 0.42)' : (f.category === 'rug' ? 'rgba(56, 189, 248, 0.14)' : 'rgba(56, 189, 248, 0.30)'));
    ctx.strokeStyle = isSelectedFurn ? '#53e2c2' : (f.category === 'glass_partition' ? '#bae6fd' : '#38bdf8');
    ctx.lineWidth = isSelectedFurn ? 2.5 : 1;
    ctx.fillRect(-fw * 0.5, -fd * 0.5, fw, fd);
    ctx.strokeRect(-fw * 0.5, -fd * 0.5, fw, fd);

    // Planner 5D staircase treads + UP arrow
    if (f.category === 'staircase') {
      const steps = 8;
      ctx.strokeStyle = '#e2e8f0';
      for (let s = 1; s < steps; s++) {
        const sy = -fd * 0.5 + (fd * s) / steps;
        ctx.beginPath();
        ctx.moveTo(-fw * 0.45, sy);
        ctx.lineTo(fw * 0.45, sy);
        ctx.stroke();
      }
      ctx.beginPath();
      ctx.moveTo(0, fd * 0.35);
      ctx.lineTo(0, -fd * 0.35);
      ctx.lineTo(-5, -fd * 0.22);
      ctx.moveTo(0, -fd * 0.35);
      ctx.lineTo(5, -fd * 0.22);
      ctx.strokeStyle = '#fbbf24';
      ctx.lineWidth = 1.5;
      ctx.stroke();
    }
    ctx.restore();
  }

  // Ceiling light crosshair symbols (Planner 5D MEP)
  for (const l of sg.lights || []) {
    const lx = toX(l.position[0]);
    const ly = toY(l.position[2]);
    ctx.beginPath();
    ctx.arc(lx, ly, 5, 0, Math.PI * 2);
    ctx.moveTo(lx - 8, ly);
    ctx.lineTo(lx + 8, ly);
    ctx.moveTo(lx, ly - 8);
    ctx.lineTo(lx, ly + 8);
    ctx.strokeStyle = 'rgba(250, 204, 21, 0.7)';
    ctx.lineWidth = 1;
    ctx.stroke();
  }

  // Walls
  for (const w of sg.walls || []) {
    if (activeRoomEdit && segmentMatchesPolygon(w, activeRoomEdit.originalPolygon)) continue;
    const isSelWall = w.id === selectedWallId;
    ctx.beginPath();
    ctx.moveTo(toX(w.start.x), toY(w.start.y));
    ctx.lineTo(toX(w.end.x), toY(w.end.y));
    ctx.strokeStyle = isSelWall ? '#fbbf24' : (w.material === 'glass_railing' ? '#7dd3fc' : '#f8fafc');
    ctx.lineWidth = Math.max(isSelWall ? 5 : 3, (w.thickness || 0.16) * scale);
    ctx.lineCap = 'square';
    ctx.stroke();
  }

  const selectedRoom = (sg.rooms || []).find((room) => room.id === selectedRoomId);
  if (selectedRoom?.polygon?.length) {
    ctx.beginPath();
    selectedRoom.polygon.forEach((point, index) => {
      if (index === 0) ctx.moveTo(toX(point.x), toY(point.y));
      else ctx.lineTo(toX(point.x), toY(point.y));
    });
    ctx.closePath();
    ctx.strokeStyle = '#53e2c2';
    ctx.lineWidth = 3;
    ctx.setLineDash([7, 4]);
    ctx.stroke();
    ctx.setLineDash([]);
    for (const point of selectedRoom.polygon) {
      ctx.beginPath();
      ctx.arc(toX(point.x), toY(point.y), 6, 0, Math.PI * 2);
      ctx.fillStyle = '#53e2c2';
      ctx.fill();
      ctx.strokeStyle = '#0c1220';
      ctx.lineWidth = 2;
      ctx.stroke();
    }
  }

  if (draft) {
    const a = { x: toX(draft.start.x), y: toY(draft.start.y) };
    const b = { x: toX(draft.end.x), y: toY(draft.end.y) };
    ctx.save();
    ctx.strokeStyle = draft.tool === 'glass' ? '#7dd3fc' : '#fbbf24';
    ctx.fillStyle = draft.tool === 'floor' ? 'rgba(56, 189, 248, 0.16)' : 'rgba(251, 191, 36, 0.12)';
    ctx.lineWidth = 2;
    ctx.setLineDash([6, 4]);
    ctx.beginPath();
    if (draft.tool === 'wall' || draft.tool === 'glass' || draft.tool === 'measure') {
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(b.x, b.y);
      ctx.stroke();
    } else {
      ctx.rect(a.x, a.y, b.x - a.x, b.y - a.y);
      ctx.fill();
      ctx.stroke();
    }
    ctx.restore();
  }

  // Doors: quarter-circle swing arc + leaf (Planner 5D standard)
  for (const d of sg.doors || []) {
    const dx = toX(d.center.x);
    const dy = toY(d.center.y);
    const r = Math.max(10, d.width * scale);
    ctx.beginPath();
    ctx.moveTo(dx - r * 0.5, dy);
    ctx.arc(dx - r * 0.5, dy, r, 0, Math.PI * 0.5);
    ctx.strokeStyle = '#fbbf24';
    ctx.lineWidth = 1.6;
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(dx - r * 0.5, dy);
    ctx.lineTo(dx + r * 0.5, dy);
    ctx.strokeStyle = '#fde68a';
    ctx.lineWidth = 2.2;
    ctx.stroke();
  }

  // Windows: double-line glass pane bar
  for (const win of sg.windows || []) {
    const wx = toX(win.center.x);
    const wy = toY(win.center.y);
    const ww = Math.max(12, win.width * scale * 0.5);
    ctx.fillStyle = '#0ea5e9';
    ctx.fillRect(wx - ww * 0.5, wy - 3, ww, 6);
    ctx.strokeStyle = '#e0f2fe';
    ctx.lineWidth = 1;
    ctx.strokeRect(wx - ww * 0.5, wy - 3, ww, 6);
  }

  for (const annotation of sg.annotations || []) {
    ctx.save();
    ctx.strokeStyle = annotation.color || '#fbbf24';
    ctx.fillStyle = annotation.color || '#fbbf24';
    ctx.lineWidth = 2;
    if (annotation.type === 'text' && annotation.position) {
      ctx.font = '600 14px Inter, sans-serif';
      ctx.fillText(annotation.text || '', toX(annotation.position[0]), toY(annotation.position[1]));
    } else if (annotation.start && annotation.end) {
      const a={x:toX(annotation.start.x),y:toY(annotation.start.y)};
      const b={x:toX(annotation.end.x),y:toY(annotation.end.y)};
      if(annotation.type==='rect') { ctx.globalAlpha=0.18;ctx.fillRect(a.x,a.y,b.x-a.x,b.y-a.y);ctx.globalAlpha=1;ctx.strokeRect(a.x,a.y,b.x-a.x,b.y-a.y); }
      else { ctx.beginPath();ctx.moveTo(a.x,a.y);ctx.lineTo(b.x,b.y);ctx.stroke();ctx.font='11px Inter, sans-serif';ctx.fillText(`${Math.hypot(annotation.end.x-annotation.start.x,annotation.end.y-annotation.start.y).toFixed(2)} m`,(a.x+b.x)/2,(a.y+b.y)/2-5); }
    }
    ctx.restore();
  }

  // Legend
  ctx.fillStyle = '#94a3b8';
  ctx.font = '11px Inter, sans-serif';
  ctx.textAlign = 'left';
  ctx.fillText(
    `Footprint: ${bw.toFixed(1)}m × ${bd.toFixed(1)}m · Rooms: ${sg.rooms.length} · Walls: ${sg.walls.length} · Doors: ${sg.doors.length} · Windows: ${sg.windows.length}`,
    18,
    canvas.height - 16
  );
}

function segmentMatchesPolygon(wall, polygon) {
  if (!polygon?.length) return false;
  const distanceToLine = (point, a, b) => {
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    return Math.abs(dy * point.x - dx * point.y + b.x * a.y - b.y * a.x) / (Math.hypot(dx, dy) || 1);
  };
  return polygon.some((a, index) => {
    const b = polygon[(index + 1) % polygon.length];
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const length = Math.hypot(dx, dy) || 1;
    const projection = (point) => ((point.x - a.x) * dx + (point.y - a.y) * dy) / length;
    const overlap = Math.min(length, Math.max(projection(wall.start), projection(wall.end)))
      - Math.max(0, Math.min(projection(wall.start), projection(wall.end)));
    return overlap > 0.05 && distanceToLine(wall.start, a, b) < 0.2 && distanceToLine(wall.end, a, b) < 0.2;
  });
}

export function attachRoomResize(
  canvas,
  {
    getResult,
    onSelect,
    onSelectFurniture,
    onMoveFurniture,
    onSelectWall,
    onPreview,
    onCommit,
    getTool,
    getGridSize,
    snapEnabled,
    onToolAction,
    onMeasure,
  }
) {
  let selectedRoomId = null;
  let selectedFurnitureId = null;
  let selectedWallId = null;
  let drag = null;
  const metrics = () => {
    const result = getResult();
    if (!result?.scene_graph) return null;
    const [bw, bd] = result.scene_graph.bounds_meters || [13, 12];
    const pad = 56;
    const scale = Math.min((canvas.width - pad * 2) / (bw + 4), (canvas.height - pad * 2) / (bd + 4));
    const ox = (canvas.width - (bw + 4) * scale) * 0.5 + 2 * scale;
    const oy = (canvas.height - (bd + 4) * scale) * 0.5 + 2 * scale;
    return { scale, ox, oy, toCanvas: (x, y) => ({ x: ox + x * scale, y: oy + y * scale }) };
  };
  const canvasPoint = (event) => {
    const rect = canvas.getBoundingClientRect();
    return { x: (event.clientX - rect.left) * canvas.width / rect.width, y: (event.clientY - rect.top) * canvas.height / rect.height };
  };
  const worldPoint = (point) => {
    const m = metrics();
    return m ? { x: (point.x - m.ox) / m.scale, y: (point.y - m.oy) / m.scale } : null;
  };
  const snapPoint = (point) => {
    if (!snapEnabled?.()) return point;
    const grid = Math.max(0.05, Number(getGridSize?.()) || 0.25);
    return { x: Math.max(0, Math.round(point.x / grid) * grid), y: Math.max(0, Math.round(point.y / grid) * grid) };
  };
  const repaint = (activeRoomEdit = null, draft = null) =>
    render2DPlan(canvas, getResult(), { selectedRoomId, selectedFurnitureId, selectedWallId, activeRoomEdit, draft });
  const pointSegmentDistance = (p, a, b) => {
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const t = Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / (dx * dx + dy * dy || 1)));
    return Math.hypot(p.x - (a.x + t * dx), p.y - (a.y + t * dy));
  };
  const findFurnitureHit = (canvasPt) => {
    const result = getResult();
    const m = metrics();
    if (!result?.scene_graph || !m) return null;
    for (let i = result.scene_graph.furniture.length - 1; i >= 0; i--) {
      const f = result.scene_graph.furniture[i];
      const fc = m.toCanvas(f.position[0], f.position[2]);
      const hw = Math.max(10, (f.size[0] * m.scale) * 0.5);
      const hd = Math.max(10, (f.size[2] * m.scale) * 0.5);
      if (Math.abs(canvasPt.x - fc.x) <= hw && Math.abs(canvasPt.y - fc.y) <= hd) {
        return f;
      }
    }
    return null;
  };
  const findWallHit = (canvasPt) => {
    const result = getResult();
    const m = metrics();
    if (!result?.scene_graph || !m) return null;
    let best = null;
    for (const w of result.scene_graph.walls || []) {
      const pa = m.toCanvas(w.start.x, w.start.y);
      const pb = m.toCanvas(w.end.x, w.end.y);
      const d = pointSegmentDistance(canvasPt, pa, pb);
      if (d < 8 && (!best || d < best.d)) best = { wall: w, d };
    }
    return best?.wall || null;
  };
  const findHit = (point) => {
    const result = getResult();
    const m = metrics();
    if (!result?.scene_graph || !m) return null;
    let closest = null;
    for (const room of result.scene_graph.rooms) {
      for (let i = 0; i < room.polygon.length; i++) {
        const a = room.polygon[i];
        const b = room.polygon[(i + 1) % room.polygon.length];
        const pa = m.toCanvas(a.x, a.y);
        const pb = m.toCanvas(b.x, b.y);
        const da = Math.hypot(point.x - pa.x, point.y - pa.y);
        if (da < 13 && (!closest || da < closest.distance)) closest = { room, kind: 'corner', index: i, distance: da };
        const de = pointSegmentDistance(point, pa, pb);
        if (de < 10 && (!closest || de < closest.distance)) closest = { room, kind: 'edge', index: i, distance: de };
      }
    }
    return closest;
  };
  const validPolygon = (points) => {
    let twiceArea = 0;
    for (let i = 0; i < points.length; i++) {
      const a = points[i];
      const b = points[(i + 1) % points.length];
      if (Math.hypot(a.x - b.x, a.y - b.y) < 0.5 || a.x < 0 || a.y < 0) return false;
      twiceArea += a.x * b.y - b.x * a.y;
    }
    return Math.abs(twiceArea) * 0.5 >= 1.0;
  };

  canvas.addEventListener('pointerdown', (event) => {
    if (event.button !== 0) return;
    const tool = getTool?.() || 'select';
    const clickedWorldPoint = snapPoint(worldPoint(canvasPoint(event)));
    if (!clickedWorldPoint) return;
    if (tool === 'room' || tool === 'floor' || tool === 'wall' || tool === 'glass' || tool === 'shape' || tool === 'measure') {
      drag = { kind: 'draw', tool, startPoint: clickedWorldPoint, endPoint: clickedWorldPoint, pointerId: event.pointerId };
      canvas.setPointerCapture(event.pointerId);
      event.preventDefault();
      return;
    }
    if (tool !== 'select') {
      onToolAction?.({ tool, point: clickedWorldPoint });
      event.preventDefault();
      return;
    }
    const cPt = canvasPoint(event);
    const furnHit = findFurnitureHit(cPt);
    if (furnHit) {
      selectedFurnitureId = furnHit.id;
      selectedWallId = null;
      onSelectFurniture?.(furnHit.id);
      const wPt = worldPoint(cPt);
      drag = {
        kind: 'furniture',
        furnitureId: furnHit.id,
        startWorld: wPt,
        origPos: [...furnHit.position],
        changed: false,
      };
      canvas.setPointerCapture(event.pointerId);
      canvas.style.cursor = 'grabbing';
      repaint();
      event.preventDefault();
      return;
    }
    const hit = findHit(cPt);
    if (hit) {
      selectedRoomId = hit.room.id;
      selectedFurnitureId = null;
      selectedWallId = null;
      onSelect?.(selectedRoomId);
      const originalPolygon = hit.room.polygon.map((p) => ({ x: p.x, y: p.y }));
      const point = worldPoint(cPt);
      drag = { roomId: hit.room.id, kind: hit.kind, index: hit.index, originalPolygon, startPoint: point, changed: false };
      canvas.setPointerCapture(event.pointerId);
      canvas.style.cursor = hit.kind === 'corner' ? 'crosshair' : 'move';
      event.preventDefault();
      return;
    }
    const wallHit = findWallHit(cPt);
    if (wallHit) {
      selectedWallId = wallHit.id;
      selectedFurnitureId = null;
      onSelectWall?.(wallHit.id);
      repaint();
      event.preventDefault();
      return;
    }
    // Click inside room interior selects room/floor zone
    const wPt = worldPoint(cPt);
    const rooms = getResult()?.scene_graph.rooms || [];
    const interior = rooms.find((r) => {
      let inside = false;
      for (let i = 0, j = r.polygon.length - 1; i < r.polygon.length; j = i++) {
        const a = r.polygon[i], b = r.polygon[j];
        if (((a.y > wPt.y) !== (b.y > wPt.y)) && wPt.x < (b.x - a.x) * (wPt.y - a.y) / ((b.y - a.y) || 1e-9) + a.x) inside = !inside;
      }
      return inside;
    });
    if (interior) {
      selectedRoomId = interior.id;
      selectedWallId = null;
      selectedFurnitureId = null;
      onSelect?.(interior.id);
      repaint();
    }
  });

  canvas.addEventListener('pointermove', (event) => {
    const point = canvasPoint(event);
    if (drag?.kind === 'furniture') {
      const current = worldPoint(point);
      if (!current) return;
      const dx = current.x - drag.startWorld.x;
      const dz = current.y - drag.startWorld.y;
      const snapped = snapPoint({ x: drag.origPos[0] + dx, y: drag.origPos[2] + dz });
      const furn = getResult()?.scene_graph.furniture.find((item) => item.id === drag.furnitureId);
      if (furn) {
        furn.position[0] = snapped.x;
        furn.position[2] = snapped.y;
        drag.changed = Math.hypot(snapped.x - drag.origPos[0], snapped.y - drag.origPos[2]) > 0.02;
        repaint();
      }
      return;
    }
    if (drag?.kind === 'draw') {
      const endPoint = snapPoint(worldPoint(point));
      drag.endPoint = endPoint;
      repaint(null, { tool: drag.tool, start: drag.startPoint, end: endPoint });
      const distance = Math.hypot(endPoint.x - drag.startPoint.x, endPoint.y - drag.startPoint.y);
      onMeasure?.(distance, drag.tool);
      return;
    }
    if (!drag) {
      const hit = findHit(point);
      canvas.style.cursor = hit ? (hit.kind === 'corner' ? 'crosshair' : 'grab') : 'default';
      return;
    }
    const current = worldPoint(point);
    if (!current) return;
    const next = drag.originalPolygon.map((p) => ({ ...p }));
    if (drag.kind === 'corner') {
      const x = Math.max(0, current.x);
      const y = Math.max(0, current.y);
      const previousIndex = (drag.index - 1 + next.length) % next.length;
      const nextIndex = (drag.index + 1) % next.length;
      next[drag.index] = { x, y };
      for (const neighborIndex of [previousIndex, nextIndex]) {
        const base = drag.originalPolygon[neighborIndex];
        const horizontalEdge = Math.abs(base.x - drag.originalPolygon[drag.index].x)
          >= Math.abs(base.y - drag.originalPolygon[drag.index].y);
        next[neighborIndex] = horizontalEdge
          ? { x, y: base.y }
          : { x: base.x, y };
      }
    } else {
      const a = drag.originalPolygon[drag.index];
      const b = drag.originalPolygon[(drag.index + 1) % drag.originalPolygon.length];
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const length = Math.hypot(dx, dy) || 1;
      const nx = -dy / length;
      const ny = dx / length;
      const amount = (current.x - drag.startPoint.x) * nx + (current.y - drag.startPoint.y) * ny;
      const movedA = { x: Math.max(0, a.x + nx * amount), y: Math.max(0, a.y + ny * amount) };
      const movedB = { x: Math.max(0, b.x + nx * amount), y: Math.max(0, b.y + ny * amount) };
      next[drag.index] = movedA;
      next[(drag.index + 1) % next.length] = movedB;
    }
    if (!validPolygon(next)) return;
    drag.changed = next.some((p, i) => Math.hypot(p.x - drag.originalPolygon[i].x, p.y - drag.originalPolygon[i].y) > 0.02);
    onPreview?.(drag.roomId, next);
    repaint({ roomId: drag.roomId, originalPolygon: drag.originalPolygon });
  });

  const finishDrag = () => {
    if (!drag) return;
    const finished = drag;
    drag = null;
    canvas.style.cursor = 'default';
    if (finished.kind === 'draw') {
      const distance = Math.hypot(finished.endPoint.x - finished.startPoint.x, finished.endPoint.y - finished.startPoint.y);
      if (distance >= 0.2) onToolAction?.({ tool: finished.tool, start: finished.startPoint, end: finished.endPoint });
      onMeasure?.(distance, finished.tool, true);
    } else if (finished.kind === 'furniture' && finished.changed) {
      const furn = getResult()?.scene_graph.furniture.find((item) => item.id === finished.furnitureId);
      if (furn) onMoveFurniture?.(furn.id, [...furn.position]);
    } else if (finished.changed) {
      const room = getResult()?.scene_graph.rooms.find((item) => item.id === finished.roomId);
      if (room) onCommit?.(finished.roomId, room.polygon.map((p) => ({ x: p.x, y: p.y })), finished.originalPolygon);
    }
    repaint();
  };
  canvas.addEventListener('pointerup', finishDrag);
  canvas.addEventListener('pointercancel', finishDrag);
}

import { SpatialViewer } from '/static/js/viewer.js';
import { attachRoomResize, render2DPlan } from '/static/js/floorplan2d.js';

let currentResult = null;
let selectedFile = null;
let selectedFurnitureId = null;
let selectedRoomId = null;
let selectedWallId = null;
let loadingStartedAt = 0;
let loadingEstimateMs = 8000;
let loadingEstimateKey = 'synth-local';
let loadingTimer = null;

const threeContainer = document.getElementById('three-container');
const plan2dCanvas = document.getElementById('plan2d-canvas');
const loadingEl = document.getElementById('loading-overlay');
const loadingText = document.getElementById('loading-text');
const loadingTime = document.getElementById('loading-time');
const hudStatus = document.getElementById('hud-status');
const hudTelemetry = document.getElementById('hud-telemetry');
const mobilePad = document.getElementById('mobile-pad');
const editorEmpty = document.getElementById('editor-empty');
const editorFields = document.getElementById('editor-fields');
const mouseTransformTools = document.getElementById('mouse-transform-tools');
const sceneGraphCard = document.getElementById('scene-graph-card');
const sceneGraphTree = document.getElementById('scene-graph-tree');
const roomEditorFields = document.getElementById('room-editor-fields');
const wallEditorFields = document.getElementById('wall-editor-fields');
const viewportWrap = document.querySelector('.viewport-wrap');
let activeEditorTool = 'select';
const planUndo = [];
const planRedo = [];

const objectTemplates = {
  armchair: { name: 'Armchair', size: [0.9, 0.82, 0.9], material: 'fabric_linen' },
  sectional_sofa: { name: 'Sectional Sofa', size: [2.8, 0.82, 1.8], material: 'fabric_linen' },
  sofa: { name: 'Sofa', size: [2.1, 0.82, 0.92], material: 'fabric_linen' },
  loveseat: { name: 'Loveseat', size: [1.65, 0.82, 0.88], material: 'fabric_linen' },
  bed_king: { name: 'King Bed', size: [1.92, 1.05, 2.08], material: 'fabric_linen' },
  bed_queen: { name: 'Queen Bed', size: [1.62, 1.05, 2.08], material: 'fabric_linen' },
  bed_single: { name: 'Single Bed', size: [0.98, 0.85, 2.02], material: 'fabric_linen' },
  desk: { name: 'Desk', size: [1.35, 0.76, 0.65], material: 'wood_oak' },
  office_chair: { name: 'Office Chair', size: [0.62, 1.05, 0.62], material: 'fabric_linen' },
  bookshelf: { name: 'Bookshelf', size: [0.9, 1.9, 0.32], material: 'wood_oak' },
  wardrobe: { name: 'Wardrobe', size: [1.6, 2.15, 0.62], material: 'wood_oak' },
  coffee_table: { name: 'Coffee Table', size: [0.72, 0.42, 1.15], material: 'wood_oak' },
  dining_table: { name: 'Dining Table', size: [1.15, 0.76, 1.85], material: 'wood_oak' },
  dining_chair: { name: 'Dining Chair', size: [0.48, 0.86, 0.48], material: 'wood_oak' },
  barstool: { name: 'Bar Stool', size: [0.4, 0.72, 0.4], material: 'wood_oak' },
  kitchen_island: { name: 'Kitchen Island', size: [0.95, 0.92, 2.2], material: 'wood_oak' },
  kitchen_counter: { name: 'Kitchen Counter', size: [0.65, 0.92, 2.6], material: 'wood_oak' },
  vanity_sink: { name: 'Vanity Sink', size: [1.35, 0.86, 0.52], material: 'ceramic_white' },
  tv_console: { name: 'TV Console', size: [0.44, 0.55, 1.8], material: 'wood_oak' },
  fridge: { name: 'Refrigerator', size: [0.74, 1.95, 0.76], material: 'brushed_steel' },
  dresser: { name: 'Dresser', size: [1.1, 0.88, 0.5], material: 'wood_oak' },
  side_table: { name: 'Side Table', size: [0.48, 0.5, 0.48], material: 'wood_oak' },
  floor_lamp: { name: 'Floor Lamp', size: [0.38, 1.7, 0.38], material: 'brushed_brass' },
  nightstand: { name: 'Nightstand', size: [0.5, 0.54, 0.45], material: 'wood_oak' },
  toilet: { name: 'Toilet', size: [0.45, 0.76, 0.68], material: 'ceramic_white' },
  sink: { name: 'Sink', size: [0.62, 0.86, 0.52], material: 'ceramic_white' },
  bathtub: { name: 'Bathtub', size: [1.45, 0.6, 0.86], material: 'ceramic_white' },
  shower: { name: 'Shower', size: [1.45, 2.05, 0.86], material: 'ceramic_white' },
  lamp: { name: 'Lamp', size: [0.38, 1.62, 0.38], material: 'brushed_brass' },
  plant: { name: 'Plant', size: [0.42, 0.95, 0.42], material: 'foliage_green' },
  cabinet: { name: 'Cabinet', size: [0.7, 1.8, 0.5], material: 'wood_oak' },
  staircase: { name: 'Staircase', size: [2.8, 2.85, 3.6], material: 'wood_oak' },
  glass_partition: { name: 'Glass Partition', size: [2.0, 2.4, 0.08], material: 'glass_railing' },
  rug: { name: 'Area Rug', size: [2.8, 0.02, 3.2], material: 'fabric_rug' },
  washing_machine: { name: 'Washing Machine', size: [0.62, 0.86, 0.62], material: 'brushed_steel' },
  oven: { name: 'Oven', size: [0.6, 0.9, 0.62], material: 'brushed_steel' },
  dishwasher: { name: 'Dishwasher', size: [0.6, 0.85, 0.62], material: 'brushed_steel' },
  plant_large: { name: 'Large Plant', size: [0.72, 1.45, 0.72], material: 'foliage_green' },
};

const viewer = new SpatialViewer(threeContainer, {
  onTelemetry: ({ fps, pos }) => {
    hudTelemetry.textContent = 'FPS: ' + fps + ' · Pos: (' + pos[0] + ', ' + pos[1] + ', ' + pos[2] + ')';
  },
  onStatus: (msg) => {
    hudStatus.textContent = msg;
  },
  onSelectFurniture: (id, enterEditMode) => selectFurniture(id, enterEditMode),
  onFurnitureTransform: (id, pivot) => updateFurnitureFromMouse(id, pivot),
});

attachRoomResize(plan2dCanvas, {
  getResult: () => currentResult,
  onSelect: (roomId) => {
    selectedRoomId = roomId;
    selectedWallId = null;
    wallEditorFields.classList.add('hidden');
    sceneGraphCard.classList.remove('hidden');
    document.getElementById('btn-scene-graph').setAttribute('aria-expanded', 'true');
    const room = currentResult?.scene_graph.rooms.find((item) => item.id === roomId);
    if (room) hudStatus.textContent = `${room.name} selected · drag corner/edge to resize or change floor/tiles`;
    renderSelectedRoomEditor(room);
    renderPlan();
  },
  onSelectFurniture: (furnitureId) => {
    selectedWallId = null;
    wallEditorFields.classList.add('hidden');
    selectFurniture(furnitureId, false);
    renderPlan();
  },
  onMoveFurniture: async (furnitureId, position) => {
    if (!currentResult) return;
    const updated = structuredClone(currentResult.scene_graph.furniture);
    const item = updated.find((f) => f.id === furnitureId);
    if (!item) return;
    item.position = position;
    await saveFurniture(updated, 'Moving object and rebuilding 3D model...');
  },
  onSelectWall: (wallId) => {
    selectedWallId = wallId;
    selectedRoomId = null;
    roomEditorFields.classList.add('hidden');
    sceneGraphCard.classList.remove('hidden');
    document.getElementById('btn-scene-graph').setAttribute('aria-expanded', 'true');
    const wall = currentResult?.scene_graph.walls.find((w) => w.id === wallId);
    renderSelectedWallEditor(wall);
    renderPlan();
  },
  onPreview: (roomId, polygon) => updateRoomPreview(roomId, polygon),
  onCommit: (roomId, polygon, originalPolygon) => saveRoomPolygon(roomId, polygon, originalPolygon),
  getTool: () => activeEditorTool,
  getGridSize: () => document.getElementById('editor-grid-size').value,
  snapEnabled: () => document.getElementById('editor-snap').checked,
  onToolAction: (action) => applyCanvasTool(action),
  onMeasure: (distance, tool, final) => {
    const readout = document.getElementById('editor-measure-readout');
    if (tool === 'measure') readout.textContent = `${distance.toFixed(2)} m${final ? ' measured' : ''}`;
  },
});

async function commitPlanGraph(graph, message = 'Updating plan and 3D model...', { history = true } = {}) {
  if (!currentResult) return;
  if (history) {
    planUndo.push(structuredClone(currentResult.scene_graph));
    if (planUndo.length > 30) planUndo.shift();
    planRedo.length = 0;
    updatePlanHistoryButtons();
  }
  graph.scene_id = currentResult.scene_graph.scene_id;
  graph.title = currentResult.scene_graph.title;
  graph.source_type = currentResult.scene_graph.source_type;
  graph.style_preset = currentResult.scene_graph.style_preset;
  setLoading(true, message, estimateFor('edit-fast', 8000), 'edit-fast');
  try {
    const response = await fetch(`/api/jobs/${currentResult.job_id}/scene-graph`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scene_graph: graph }),
    });
    if (!response.ok) throw new Error(await response.text());
    await applyResult(await response.json());
  } catch (error) {
    hudStatus.textContent = 'Could not update plan: ' + error.message;
  } finally { setLoading(false); }
}

function updatePlanHistoryButtons() {
  document.getElementById('btn-editor-undo').disabled = !planUndo.length;
  document.getElementById('btn-editor-redo').disabled = !planRedo.length;
}

function pointInRoom(p, polygon) {
  let inside = false;
  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
    const a = polygon[i], b = polygon[j];
    if (((a.y > p.y) !== (b.y > p.y)) && p.x < (b.x - a.x) * (p.y - a.y) / ((b.y - a.y) || 1e-9) + a.x) inside = !inside;
  }
  return inside;
}

async function applyCanvasTool({ tool, point, start, end }) {
  if (!currentResult) return;
  const graph = structuredClone(currentResult.scene_graph);
  const id = `${tool}_${Date.now()}`;
  const center = start && end ? { x: (start.x + end.x) / 2, y: (start.y + end.y) / 2 } : point;
  if ((tool === 'room' || tool === 'floor') && start && end) {
    const x0 = Math.min(start.x, end.x), x1 = Math.max(start.x, end.x);
    const y0 = Math.min(start.y, end.y), y1 = Math.max(start.y, end.y);
    if (x1 - x0 < 0.6 || y1 - y0 < 0.6) return;
    const polygon = [{x:x0,y:y0},{x:x1,y:y0},{x:x1,y:y1},{x:x0,y:y1}];
    const roomId = `room_${Date.now()}`;
    const floorMat = document.getElementById('editor-floor-material').value || 'oak_hardwood';
    const isFloorOnly = tool === 'floor';
    const name = isFloorOnly
      ? (`Floor / Tiles (${floorMat.replace('_', ' ')})`)
      : (document.getElementById('editor-room-name').value.trim() || 'New Room');
    const rtype = isFloorOnly ? 'floor_zone' : document.getElementById('editor-room-type').value;
    const colorMap = {
      oak_hardwood: '#e8dcc4', walnut_hardwood: '#cbb79f', ceramic_tile: '#cfe2ec',
      travertine_tile: '#e3d9c6', marble_quartz: '#eef0f2', stone_paver: '#d5d8dc',
    };
    graph.rooms.push({
      id: roomId, name, room_type: rtype, polygon,
      center: { x: (x0 + x1) / 2, y: (y0 + y1) / 2 },
      area_sqm: (x1 - x0) * (y1 - y0),
      floor_material: floorMat,
      ceiling_height: 2.85,
      color_hint: colorMap[floorMat] || '#e8dcc4',
    });
    if (!isFloorOnly) {
      polygon.forEach((a, i) => graph.walls.push({ id: `wall_${roomId}_${i}`, start: a, end: polygon[(i + 1) % 4], thickness: 0.16, height: 2.85, is_exterior: false, material: 'plaster_warm' }));
    }
  } else if ((tool === 'wall' || tool === 'glass') && start && end) {
    if (Math.hypot(end.x - start.x, end.y - start.y) < 0.4) return;
    if (Math.abs(end.x - start.x) >= Math.abs(end.y - start.y)) end.y = start.y; else end.x = start.x;
    const isGlass = tool === 'glass';
    graph.walls.push({
      id, start, end,
      thickness: isGlass ? 0.08 : 0.16,
      height: isGlass ? 2.4 : 2.85,
      is_exterior: false,
      material: isGlass ? 'glass_railing' : 'plaster_warm',
    });
  } else if (tool === 'shape' && start && end) {
    graph.annotations.push({id, type:'rect', start, end, color:'#fbbf24'});
  } else if (tool === 'measure' && start && end) {
    graph.annotations.push({id, type:'measure', start, end});
  } else if (tool === 'text' && point) {
    const text = window.prompt('Text to add to the floor plan:');
    if (!text?.trim()) return;
    graph.annotations.push({id, type:'text', text:text.trim(), position:[point.x,point.y]});
  } else if (tool === 'furniture' && point) {
    const category = document.getElementById('editor-furniture-type').value || 'sofa';
    const template = objectTemplates[category] || objectTemplates.sofa;
    let room = graph.rooms.find((item) => pointInRoom(point, item.polygon));
    if (!room && graph.rooms.length) room = graph.rooms.reduce((best,r) => Math.hypot(r.center.x-point.x,r.center.y-point.y) < Math.hypot(best.center.x-point.x,best.center.y-point.y) ? r : best);
    if (!room) { hudStatus.textContent = 'Add a room before placing furniture'; return; }
    graph.furniture.push({id, name:template.name, category, room_id:room.id, position:[point.x,0,point.y], size:template.size, rotation_y_deg:0, material:template.material, asset_source:'procedural', external_glb_url:null});
  } else if ((tool === 'door' || tool === 'window') && point) {
    if (!graph.walls.length) { hudStatus.textContent = 'Draw a wall before placing an opening'; return; }
    const wall = graph.walls.reduce((best,w) => {
      const dx=w.end.x-w.start.x,dy=w.end.y-w.start.y,t=Math.max(0,Math.min(1,((point.x-w.start.x)*dx+(point.y-w.start.y)*dy)/(dx*dx+dy*dy||1)));
      const p={x:w.start.x+t*dx,y:w.start.y+t*dy};
      return Math.hypot(p.x-point.x,p.y-point.y)<best.d?{w,p,d:Math.hypot(p.x-point.x,p.y-point.y)}:best;
    }, {d:Infinity}).w;
    const dx=wall.end.x-wall.start.x,dy=wall.end.y-wall.start.y,t=Math.max(0,Math.min(1,((point.x-wall.start.x)*dx+(point.y-wall.start.y)*dy)/(dx*dx+dy*dy||1)));
    const opening={id,wall_id:wall.id,center:{x:wall.start.x+t*dx,y:wall.start.y+t*dy}};
    if (tool==='door') graph.doors.push({...opening,width:0.92,height:2.12,swing_deg:90,style:'wood_door'});
    else graph.windows.push({...opening,width:1.4,height:1.35,sill_height:0.85});
  } else if (tool === 'erase' && point) {
    const near = (x,y) => Math.hypot(x-point.x,y-point.y) < 0.6;
    const fi=graph.furniture.findIndex(f=>near(f.position[0],f.position[2]));
    if(fi>=0) graph.furniture.splice(fi,1);
    else {
      const wi=graph.walls.findIndex(w=>{const dx=w.end.x-w.start.x,dy=w.end.y-w.start.y,t=Math.max(0,Math.min(1,((point.x-w.start.x)*dx+(point.y-w.start.y)*dy)/(dx*dx+dy*dy||1))); return near(w.start.x+t*dx,w.start.y+t*dy);});
      if(wi>=0){const wid=graph.walls[wi].id;graph.walls.splice(wi,1);graph.doors=graph.doors.filter(x=>x.wall_id!==wid);graph.windows=graph.windows.filter(x=>x.wall_id!==wid);}
      else {const ri=graph.rooms.findIndex(r=>pointInRoom(point,r.polygon));if(ri>=0){const rid=graph.rooms[ri].id;graph.rooms.splice(ri,1);graph.furniture=graph.furniture.filter(f=>f.room_id!==rid);graph.lights=graph.lights.filter(l=>l.room_id!==rid);}}
    }
  } else return;
  await commitPlanGraph(graph, 'Updating plan and 3D model...');
}

function renderPlan() {
  render2DPlan(plan2dCanvas, currentResult, { selectedRoomId, selectedFurnitureId, selectedWallId });
}

function renderSelectedWallEditor(wall) {
  wallEditorFields.classList.toggle('hidden', !wall);
  if (!wall) return;
  const len = Math.hypot(wall.end.x - wall.start.x, wall.end.y - wall.start.y);
  document.getElementById('wall-size-summary').textContent = `Length: ${len.toFixed(2)} m · ${wall.material === 'glass_railing' ? 'Glass Wall' : 'Solid Wall'}`;
  document.getElementById('wall-material-input').value = wall.material || 'plaster_warm';
  document.getElementById('wall-height-input').value = wall.height || 2.85;
  document.getElementById('wall-thick-input').value = wall.thickness || 0.16;
}

function updateRoomPreview(roomId, polygon) {
  const room = currentResult?.scene_graph.rooms.find((item) => item.id === roomId);
  if (!room) return;
  room.polygon = polygon;
  room.area_sqm = Number(Math.abs(polygon.reduce((sum, point, index) => {
    const next = polygon[(index + 1) % polygon.length];
    return sum + point.x * next.y - next.x * point.y;
  }, 0) * 0.5).toFixed(2));
  room.center = {
    x: Number((polygon.reduce((sum, point) => sum + point.x, 0) / polygon.length).toFixed(2)),
    y: Number((polygon.reduce((sum, point) => sum + point.y, 0) / polygon.length).toFixed(2)),
  };
}

function renderSelectedRoomEditor(room) {
  roomEditorFields.classList.toggle('hidden', !room);
  if (!room) return;
  document.getElementById('room-name-input').value = room.name;
  const typeSelect = document.getElementById('room-type-input');
  typeSelect.value = [...typeSelect.options].some((option) => option.value === room.room_type)
    ? room.room_type
    : 'living_room';
  const floorMatSelect = document.getElementById('room-floor-material');
  if (floorMatSelect) {
    floorMatSelect.value = [...floorMatSelect.options].some((o) => o.value === room.floor_material)
      ? room.floor_material
      : 'oak_hardwood';
  }
  const xs = room.polygon.map((point) => point.x);
  const ys = room.polygon.map((point) => point.y);
  const width = Math.max(...xs) - Math.min(...xs);
  const depth = Math.max(...ys) - Math.min(...ys);
  document.getElementById('room-size-summary').textContent = `${width.toFixed(2)} m × ${depth.toFixed(2)} m bounds · ${room.area_sqm.toFixed(2)} m² area`;
  const mergeTarget = document.getElementById('room-merge-target');
  mergeTarget.replaceChildren();
  for (const other of currentResult.scene_graph.rooms.filter((item) => item.id !== room.id)) {
    const option = document.createElement('option');
    option.value = other.id;
    option.textContent = other.name;
    mergeTarget.appendChild(option);
  }
  document.getElementById('btn-merge-rooms').disabled = mergeTarget.options.length === 0;
}

async function updateRoomStructure(url, body, message) {
  if (!currentResult) return;
  setLoading(true, message, estimateFor('room-fast', 8000), 'room-fast');
  try {
    const response = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(await response.text());
    await applyResult(await response.json());
  } catch (error) {
    hudStatus.textContent = 'Could not update rooms: ' + error.message;
  } finally {
    setLoading(false);
  }
}

async function saveRoomPolygon(roomId, polygon, originalPolygon, metadata = {}) {
  if (!currentResult) return;
  const previous = structuredClone(currentResult);
  setLoading(true, 'Resizing room and rebuilding the 3D model...', estimateFor('room-fast', 8000), 'room-fast');
  try {
    const response = await fetch(`/api/jobs/${currentResult.job_id}/rooms/${roomId}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ polygon, ...metadata }),
    });
    if (!response.ok) throw new Error(await response.text());
    await applyResult(await response.json());
    hudStatus.textContent = 'Room resized · 3D walls and scene updated';
  } catch (error) {
    currentResult = previous;
    updateRoomPreview(roomId, originalPolygon);
    renderPlan();
    hudStatus.textContent = 'Could not resize room: ' + error.message;
  } finally {
    setLoading(false);
  }
}

function formatDuration(ms) {
  const seconds = Math.max(1, Math.ceil(ms / 1000));
  if (seconds < 60) return seconds + ' sec';
  const minutes = Math.ceil(seconds / 60);
  return minutes + (minutes === 1 ? ' min' : ' min');
}

function updateLoadingEstimate() {
  if (!loadingStartedAt) return;
  const elapsed = performance.now() - loadingStartedAt;
  const remaining = loadingEstimateMs - elapsed;
  if (remaining > 0) {
    loadingTime.textContent = 'Estimated time remaining: about ' + formatDuration(remaining);
  } else {
    loadingTime.textContent = 'Still working · elapsed ' + formatDuration(elapsed) + ' (time may vary)';
  }
}

function estimateFor(key, fallbackMs) {
  const stored = Number(localStorage.getItem('architecture-duration-' + key));
  return Number.isFinite(stored) && stored > 1000 ? stored : fallbackMs;
}

function setLoading(show, msg, estimateMs, estimateKey) {
  if (show) {
    if (loadingTimer) clearInterval(loadingTimer);
    loadingStartedAt = performance.now();
    loadingEstimateKey = estimateKey || 'edit';
    loadingEstimateMs = estimateMs || estimateFor(loadingEstimateKey, 8000);
    loadingText.textContent = msg || 'Creating your 3D model...';
    loadingEl.classList.remove('hidden');
    updateLoadingEstimate();
    loadingTimer = setInterval(updateLoadingEstimate, 1000);
    return;
  }
  if (loadingStartedAt) {
    const actualMs = performance.now() - loadingStartedAt;
    if (actualMs > 1000) localStorage.setItem('architecture-duration-' + loadingEstimateKey, String(actualMs));
  }
  if (loadingTimer) clearInterval(loadingTimer);
  loadingTimer = null;
  loadingStartedAt = 0;
  loadingEl.classList.add('hidden');
}

function updateExports(result) {
  const map = {
    'dl-glb': result.exports?.glb,
    'dl-gltf': result.exports?.gltf,
    'dl-obj': result.exports?.obj,
    'dl-ply': result.exports?.ply,
    'dl-json': result.exports?.scene_graph,
  };
  for (const [id, url] of Object.entries(map)) {
    const el = document.getElementById(id);
    if (url) {
      el.href = url;
      el.classList.remove('disabled');
    } else {
      el.href = '#';
      el.classList.add('disabled');
    }
  }
  document.getElementById('btn-add-room').disabled = false;
}

function renderAddedRooms() {
  const container = document.getElementById('added-room-list');
  container.replaceChildren();
  const added = currentResult.scene_graph.rooms.filter((room) => room.id.startsWith('room_ext_'));
  if (!added.length) return;
  const heading = document.createElement('p');
  heading.className = 'muted added-room-heading';
  heading.textContent = 'Added Rooms';
  container.appendChild(heading);
  for (const room of added) {
    const row = document.createElement('div');
    row.className = 'added-room-item';
    const label = document.createElement('span');
    label.textContent = room.name;
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'btn btn-sm btn-danger';
    remove.textContent = 'Remove';
    remove.title = 'Delete added room ' + room.name;
    remove.addEventListener('click', () => removeAddedRoom(room));
    row.append(label, remove);
    container.appendChild(row);
  }
}

function renderProviderUsed(result) {
  const target = document.getElementById('provider-used');
  const providers = result.providers_used || {};
  target.replaceChildren();
  const labels = [
    ['Parser', providers.parser],
    ['Geometry', providers.geometry],
    ['Materials', providers.materials],
  ].filter((entry) => entry[1]);
  if (!labels.length) {
    target.textContent = 'Provider details are unavailable.';
    return;
  }
  for (const [label, value] of labels) {
    const row = document.createElement('p');
    row.className = 'provider-used-row';
    row.textContent = label + ': ' + value;
    target.appendChild(row);
  }
}

function renderObjectEditor(item) {
  editorFields.classList.toggle('hidden', !item);
  editorEmpty.classList.toggle('hidden', !!item);
  if (!item) return;
  document.getElementById('selected-object-label').textContent = item.name + ' · ' + item.category;
  document.getElementById('object-name').value = item.name;
  document.getElementById('object-type').value = objectTemplates[item.category] ? item.category : 'cabinet';
  document.getElementById('object-material').value = item.material || 'wood_oak';
  document.getElementById('object-width').value = item.size[0];
  document.getElementById('object-height').value = item.size[1];
  document.getElementById('object-depth').value = item.size[2];
  document.getElementById('object-x').value = item.position[0];
  document.getElementById('object-y').value = item.position[1];
  document.getElementById('object-z').value = item.position[2];
  document.getElementById('object-rotation').value = item.rotation_y_deg || 0;
}

function selectFurniture(id, enterEditMode = false) {
  selectedFurnitureId = id;
  viewer.setSelectedFurniture(id, enterEditMode);
  mouseTransformTools.classList.toggle('hidden', !enterEditMode);
  const item = id && currentResult
    ? currentResult.scene_graph.furniture.find((furniture) => furniture.id === id)
    : null;
  renderObjectEditor(item);
  renderSceneGraph(currentResult);
  if (item) hudStatus.textContent = 'Selected: ' + item.name + ' · edit dimensions or replace the object';
}

function updateFurnitureFromMouse(id, pivot) {
  const item = currentResult?.scene_graph.furniture.find((furniture) => furniture.id === id);
  if (!item || !pivot) return;
  item.position = [pivot.position.x, pivot.position.y, pivot.position.z].map((value) => Number(value.toFixed(3)));
  item.size = pivot.userData.baseSize.map((value, index) => Number((value * pivot.scale.getComponent(index)).toFixed(3)));
  item.rotation_y_deg = Number((pivot.rotation.y * 180 / Math.PI).toFixed(1));
  renderObjectEditor(item);
}

function renderSceneGraph(result) {
  sceneGraphTree.replaceChildren();
  if (!result?.scene_graph) return;
  const graph = result.scene_graph;
  const roomsById = new Map(graph.rooms.map((room) => [room.id, room]));
  for (const room of graph.rooms) {
    const section = document.createElement('details');
    section.className = 'scene-graph-room';
    section.open = true;
    const summary = document.createElement('summary');
    summary.textContent = `${room.name} · ${room.room_type}`;
    section.appendChild(summary);
    for (const item of graph.furniture.filter((furniture) => furniture.room_id === room.id)) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'scene-graph-item';
      button.textContent = `${item.name} (${item.category})`;
      button.setAttribute('aria-pressed', String(item.id === selectedFurnitureId));
      button.addEventListener('click', () => selectFurniture(item.id));
      section.appendChild(button);
    }
    sceneGraphTree.appendChild(section);
  }
  const unassigned = graph.furniture.filter((item) => !roomsById.has(item.room_id));
  if (unassigned.length) {
    const section = document.createElement('details');
    section.className = 'scene-graph-room';
    section.open = true;
    const summary = document.createElement('summary');
    summary.textContent = 'Other objects';
    section.appendChild(summary);
    for (const item of unassigned) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'scene-graph-item';
      button.textContent = `${item.name} (${item.category})`;
      button.setAttribute('aria-pressed', String(item.id === selectedFurnitureId));
      button.addEventListener('click', () => selectFurniture(item.id));
      section.appendChild(button);
    }
    sceneGraphTree.appendChild(section);
  }
}

async function saveFurniture(updatedFurniture, message) {
  if (!currentResult) return;
  setLoading(true, message || 'Updating your 3D model...', estimateFor('edit-fast', 8000), 'edit-fast');
  try {
    const response = await fetch('/api/jobs/' + currentResult.job_id + '/furniture', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ furniture: updatedFurniture }),
    });
    if (!response.ok) throw new Error(await response.text());
    await applyResult(await response.json());
  } catch (error) {
    hudStatus.textContent = 'Could not update object: ' + error.message;
  } finally {
    setLoading(false);
  }
}

async function applyResult(result) {
  currentResult = result;
  if (selectedRoomId && !result.scene_graph.rooms.some((item) => item.id === selectedRoomId)) selectedRoomId = null;
  if (selectedFurnitureId && !result.scene_graph.furniture.some((item) => item.id === selectedFurnitureId)) {
    selectedFurnitureId = null;
  }
  updateExports(result);
  renderProviderUsed(result);
  renderAddedRooms();
  renderSceneGraph(result);
  renderPlan();
  renderSelectedRoomEditor(result.scene_graph.rooms.find((room) => room.id === selectedRoomId) || null);
  renderObjectEditor(result.scene_graph.furniture.find((item) => item.id === selectedFurnitureId) || null);
  await viewer.loadSynthesisResult(result);
  viewer.setSelectedFurniture(selectedFurnitureId);
  hudStatus.textContent = result.scene_graph.title + ' · ' + result.scene_graph.rooms.length + ' rooms';
}

async function loadPresets() {
  const response = await fetch('/api/presets');
  const presets = await response.json();
  const select = document.getElementById('preset-select');
  for (const preset of presets) {
    const option = document.createElement('option');
    option.value = preset.id;
    option.textContent = preset.title;
    select.appendChild(option);
  }
  if (presets.length) {
    select.value = presets[0].id;
    await runSynthesis({ presetId: presets[0].id });
  }
}

async function runSynthesis(options) {
  const presetId = options?.presetId || '';
  const promptValue = document.getElementById('prompt-input').value.trim();
  const styleValue = document.getElementById('style-select').value;
  const providerValue = document.getElementById('provider-select').value;
  const useXatlas = document.getElementById('chk-xatlas').checked;
  const useExternalAssets = document.getElementById('chk-external-assets').checked;
  const knownWidth = Number(document.getElementById('known-width-m').value);
  const knownDepth = Number(document.getElementById('known-depth-m').value);
  const estimateKey = useExternalAssets ? 'external' : (providerValue === 'local' ? 'local-fast' : `online-${providerValue}`);
  const fallback = useExternalAssets ? 180000 : (providerValue === 'local' ? 8000 : 25000);
  const estimate = estimateFor(estimateKey, fallback);
  const form = new FormData();
  form.append('style_preset', styleValue);
  form.append('provider', providerValue);
  form.append('use_xatlas', String(useXatlas));
  form.append('use_external_assets', String(useExternalAssets));
  if (knownWidth > 0) form.append('known_width_m', String(knownWidth));
  if (knownDepth > 0) form.append('known_depth_m', String(knownDepth));
  if (selectedFile && !presetId) {
    form.append('file', selectedFile);
  } else if (presetId) {
    form.append('preset_id', presetId);
  } else if (promptValue) {
    form.append('prompt', promptValue);
  } else {
    form.append('preset_id', document.getElementById('preset-select').value || 'sample_3bhk');
  }
  setLoading(true, 'Creating your 3D model...', estimate, estimateKey);
  try {
    const response = await fetch('/api/synthesize', { method: 'POST', body: form });
    if (!response.ok) throw new Error(await response.text());
    await applyResult(await response.json());
  } catch (error) {
    hudStatus.textContent = 'Could not create model: ' + error.message;
  } finally {
    setLoading(false);
  }
}

async function removeAddedRoom(room) {
  if (!currentResult) return;
  setLoading(true, 'Removing room and updating your model...', estimateFor('room-fast', 8000), 'room-fast');
  try {
    const response = await fetch('/api/jobs/' + currentResult.job_id + '/rooms/' + encodeURIComponent(room.id), { method: 'DELETE' });
    if (!response.ok) throw new Error(await response.text());
    selectedFurnitureId = null;
    await applyResult(await response.json());
  } catch (error) {
    hudStatus.textContent = 'Could not remove room: ' + error.message;
  } finally {
    setLoading(false);
  }
}

// File upload and drag/drop stay in the input section.
const dropzone = document.getElementById('dropzone');
const fileInput = document.getElementById('file-input');
const fileLabel = document.getElementById('file-label');
dropzone.addEventListener('click', () => fileInput.click());
dropzone.addEventListener('keydown', (event) => {
  if (event.key === 'Enter' || event.key === ' ') fileInput.click();
});
dropzone.addEventListener('dragover', (event) => {
  event.preventDefault();
  dropzone.classList.add('dragover');
});
dropzone.addEventListener('dragleave', () => dropzone.classList.remove('dragover'));
dropzone.addEventListener('drop', (event) => {
  event.preventDefault();
  dropzone.classList.remove('dragover');
  if (event.dataTransfer.files?.length) {
    selectedFile = event.dataTransfer.files[0];
    fileLabel.textContent = 'Selected: ' + selectedFile.name;
    document.getElementById('preset-select').value = '';
  }
});
fileInput.addEventListener('change', () => {
  if (fileInput.files?.length) {
    selectedFile = fileInput.files[0];
    fileLabel.textContent = 'Selected: ' + selectedFile.name;
    document.getElementById('preset-select').value = '';
  }
});

document.getElementById('preset-select').addEventListener('change', (event) => {
  if (!event.target.value) return;
  selectedFile = null;
  fileLabel.textContent = 'or click to browse local file';
  runSynthesis({ presetId: event.target.value });
});

document.getElementById('btn-synthesize').addEventListener('click', () => {
  const presetId = document.getElementById('preset-select').value;
  const promptValue = document.getElementById('prompt-input').value.trim();
  runSynthesis({ presetId: !selectedFile && !promptValue ? presetId : '' });
});

document.getElementById('btn-add-room').addEventListener('click', async () => {
  if (!currentResult) return;
  setLoading(true, 'Adding room and updating your model...', estimateFor('room-fast', 8000), 'room-fast');
  try {
    const response = await fetch('/api/jobs/' + currentResult.job_id + '/add-room', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name: document.getElementById('add-room-name').value.trim() || 'Home Office',
        room_type: document.getElementById('add-room-type').value,
        width_m: Number(document.getElementById('add-room-w').value) || 3.6,
        depth_m: Number(document.getElementById('add-room-d').value) || 3.4,
      }),
    });
    if (!response.ok) throw new Error(await response.text());
    await applyResult(await response.json());
  } catch (error) {
    hudStatus.textContent = 'Could not add room: ' + error.message;
  } finally {
    setLoading(false);
  }
});

document.getElementById('object-type').addEventListener('change', (event) => {
  const template = objectTemplates[event.target.value];
  if (!template) return;
  document.getElementById('object-name').value = template.name;
  document.getElementById('object-material').value = template.material;
  document.getElementById('object-width').value = template.size[0];
  document.getElementById('object-height').value = template.size[1];
  document.getElementById('object-depth').value = template.size[2];
});

document.getElementById('btn-save-object').addEventListener('click', async () => {
  if (!currentResult || !selectedFurnitureId) return;
  const width = Number(document.getElementById('object-width').value);
  const height = Number(document.getElementById('object-height').value);
  const depth = Number(document.getElementById('object-depth').value);
  const position = ['object-x', 'object-y', 'object-z'].map((id) => Number(document.getElementById(id).value));
  if (![width, height, depth, ...position].every(Number.isFinite) || width <= 0 || height <= 0 || depth <= 0) {
    hudStatus.textContent = 'Enter valid positive dimensions and positions.';
    return;
  }
  const updated = structuredClone(currentResult.scene_graph.furniture);
  const item = updated.find((furniture) => furniture.id === selectedFurnitureId);
  if (!item) return;
  item.name = document.getElementById('object-name').value.trim() || 'Furniture';
  item.category = document.getElementById('object-type').value;
  item.material = document.getElementById('object-material').value;
  item.size = [width, height, depth];
  item.position = position;
  item.rotation_y_deg = Number(document.getElementById('object-rotation').value) || 0;
  item.asset_source = 'procedural';
  item.external_glb_url = null;
  await saveFurniture(updated, 'Applying object changes and rebuilding the model...');
});

document.getElementById('btn-delete-object').addEventListener('click', async () => {
  if (!currentResult || !selectedFurnitureId) return;
  const updated = currentResult.scene_graph.furniture.filter((item) => item.id !== selectedFurnitureId);
  selectedFurnitureId = null;
  await saveFurniture(updated, 'Removing object and rebuilding the model...');
});

document.getElementById('btn-scene-graph').addEventListener('click', () => {
  const open = sceneGraphCard.classList.contains('hidden');
  sceneGraphCard.classList.toggle('hidden', !open);
  document.getElementById('btn-scene-graph').setAttribute('aria-expanded', String(open));
});
document.getElementById('btn-close-scene-graph').addEventListener('click', () => {
  sceneGraphCard.classList.add('hidden');
  document.getElementById('btn-scene-graph').setAttribute('aria-expanded', 'false');
});

const furnitureCatalog = document.getElementById('editor-furniture-type');
for (const [key, item] of Object.entries(objectTemplates)) {
  const option = document.createElement('option'); option.value = key; option.textContent = item.name; furnitureCatalog.appendChild(option);
}
document.querySelectorAll('[data-editor-tool]').forEach((button) => button.addEventListener('click', () => {
  activeEditorTool = button.dataset.editorTool;
  document.querySelectorAll('[data-editor-tool]').forEach((item) => item.classList.toggle('active', item === button));
  document.getElementById('editor-measure-readout').textContent = `${button.textContent} tool selected`;
}));
document.getElementById('element-search').addEventListener('input', (event) => {
  const query = event.target.value.toLowerCase();
  [...furnitureCatalog.options].forEach((option) => { option.hidden = !option.textContent.toLowerCase().includes(query); });
  const first = [...furnitureCatalog.options].find((option) => !option.hidden);
  if (first) furnitureCatalog.value = first.value;
});
document.getElementById('btn-editor-undo').addEventListener('click', async () => {
  if (!currentResult || !planUndo.length) return;
  planRedo.push(structuredClone(currentResult.scene_graph));
  const previous = planUndo.pop(); updatePlanHistoryButtons();
  await commitPlanGraph(previous, 'Undoing plan change...', { history:false });
});
document.getElementById('btn-editor-redo').addEventListener('click', async () => {
  if (!currentResult || !planRedo.length) return;
  planUndo.push(structuredClone(currentResult.scene_graph));
  const next = planRedo.pop(); updatePlanHistoryButtons();
  await commitPlanGraph(next, 'Redoing plan change...', { history:false });
});
document.getElementById('btn-editor-clear').addEventListener('click', async () => {
  if (!currentResult) return;
  const graph = structuredClone(currentResult.scene_graph);
  graph.rooms=[]; graph.walls=[]; graph.doors=[]; graph.windows=[]; graph.furniture=[]; graph.lights=[]; graph.annotations=[];
  selectedRoomId=null; selectedFurnitureId=null;
  await commitPlanGraph(graph, 'Clearing plan and 3D model...');
});
document.getElementById('btn-editor-save').addEventListener('click', () => {
  if (!currentResult) return;
  localStorage.setItem('saved-floorplan', JSON.stringify(currentResult.scene_graph));
  document.getElementById('editor-measure-readout').textContent = 'Plan saved in this browser';
});
document.getElementById('btn-editor-import').addEventListener('click', () => document.getElementById('editor-plan-file').click());
document.getElementById('editor-plan-file').addEventListener('change', async (event) => {
  const file=event.target.files?.[0]; if(!file || !currentResult) return;
  try {
    const imported=JSON.parse(await file.text());
    const graph=imported.scene_graph || imported;
    if(!Array.isArray(graph.rooms) || !Array.isArray(graph.walls)) throw new Error('Choose a saved floor plan JSON file.');
    await commitPlanGraph({...structuredClone(currentResult.scene_graph),...graph}, 'Importing plan and rebuilding the 3D model...');
  } catch(error) { hudStatus.textContent='Could not import plan: '+error.message; }
  event.target.value='';
});
document.getElementById('btn-editor-export-png').addEventListener('click', () => {
  if (!currentResult) return;
  renderPlan();
  const link=document.createElement('a'); link.download='floor-plan.png'; link.href=plan2dCanvas.toDataURL('image/png'); link.click();
});
document.getElementById('btn-save-room-info').addEventListener('click', async () => {
  const room = currentResult?.scene_graph.rooms.find((item) => item.id === selectedRoomId);
  if (!room) return;
  const graph = structuredClone(currentResult.scene_graph);
  const target = graph.rooms.find((item) => item.id === room.id);
  if (!target) return;
  target.name = document.getElementById('room-name-input').value.trim() || target.name;
  target.room_type = document.getElementById('room-type-input').value;
  target.floor_material = document.getElementById('room-floor-material').value;
  await commitPlanGraph(graph, 'Updating room & floor/tile material...');
});

document.getElementById('btn-save-wall').addEventListener('click', async () => {
  if (!currentResult || !selectedWallId) return;
  const graph = structuredClone(currentResult.scene_graph);
  const wall = graph.walls.find((w) => w.id === selectedWallId);
  if (!wall) return;
  wall.material = document.getElementById('wall-material-input').value;
  wall.height = Number(document.getElementById('wall-height-input').value) || 2.85;
  wall.thickness = Number(document.getElementById('wall-thick-input').value) || 0.16;
  await commitPlanGraph(graph, 'Updating wall / glass partition...');
});

document.getElementById('btn-delete-wall').addEventListener('click', async () => {
  if (!currentResult || !selectedWallId) return;
  const graph = structuredClone(currentResult.scene_graph);
  graph.walls = graph.walls.filter((w) => w.id !== selectedWallId);
  graph.doors = graph.doors.filter((d) => d.wall_id !== selectedWallId);
  graph.windows = graph.windows.filter((w) => w.wall_id !== selectedWallId);
  selectedWallId = null;
  wallEditorFields.classList.add('hidden');
  await commitPlanGraph(graph, 'Removing wall and rebuilding 3D model...');
});
document.getElementById('btn-split-vertical').addEventListener('click', () => {
  if (!selectedRoomId || !currentResult) return;
  updateRoomStructure(`/api/jobs/${currentResult.job_id}/rooms/${selectedRoomId}/split`, { axis: 'vertical' }, 'Splitting room and rebuilding the model...');
});
document.getElementById('btn-split-horizontal').addEventListener('click', () => {
  if (!selectedRoomId || !currentResult) return;
  updateRoomStructure(`/api/jobs/${currentResult.job_id}/rooms/${selectedRoomId}/split`, { axis: 'horizontal' }, 'Splitting room and rebuilding the model...');
});
document.getElementById('btn-merge-rooms').addEventListener('click', () => {
  if (!currentResult || !selectedRoomId) return;
  updateRoomStructure(`/api/jobs/${currentResult.job_id}/merge-rooms`, {
    room_id_a: selectedRoomId,
    room_id_b: document.getElementById('room-merge-target').value,
  }, 'Merging rooms and rebuilding the model...');
});
document.querySelectorAll('[data-transform-mode]').forEach((button) => {
  button.addEventListener('click', () => {
    document.querySelectorAll('[data-transform-mode]').forEach((modeButton) => modeButton.classList.toggle('active', modeButton === button));
    viewer.setTransformMode(button.dataset.transformMode);
  });
});

document.querySelectorAll('.tab-btn').forEach((button) => {
  button.addEventListener('click', () => {
    document.querySelectorAll('.tab-btn').forEach((tab) => {
      tab.classList.remove('active');
      tab.setAttribute('aria-pressed', 'false');
    });
    button.classList.add('active');
    button.setAttribute('aria-pressed', 'true');
    const mode = button.dataset.viewMode;
    const is2d = mode === 'plan2d';
    viewportWrap.classList.toggle('is-2d-mode', is2d);
    threeContainer.classList.toggle('hidden', is2d);
    plan2dCanvas.classList.toggle('hidden', !is2d);
    document.getElementById('floorplan-tools').classList.toggle('hidden', !is2d);
    if (is2d) {
      renderPlan();
      hudStatus.textContent = '2D floor plan · select/move objects, walls, glass, stairs & floor/tiles';
    }
    else {
      viewer.setViewMode(mode);
      viewer.resize();
    }
  });
});

document.getElementById('nav-orbit').addEventListener('click', (event) => {
  document.getElementById('nav-fps').classList.remove('active');
  event.currentTarget.classList.add('active');
  mobilePad.classList.add('hidden');
  viewer.setNavMode('orbit');
});
document.getElementById('nav-fps').addEventListener('click', (event) => {
  document.getElementById('nav-orbit').classList.remove('active');
  event.currentTarget.classList.add('active');
  mobilePad.classList.remove('hidden');
  viewer.setNavMode('fps');
});
document.getElementById('nav-reset').addEventListener('click', () => viewer.resetCamera());

mobilePad.querySelectorAll('button[data-move]').forEach((button) => {
  const direction = button.dataset.move;
  button.addEventListener('pointerdown', () => viewer.setTouchMove(direction, true));
  button.addEventListener('pointerup', () => viewer.setTouchMove(direction, false));
  button.addEventListener('pointerleave', () => viewer.setTouchMove(direction, false));
});

const vrButton = document.getElementById('btn-webxr');
viewer.checkWebXRSupport().then((supported) => {
  vrButton.disabled = false;
  vrButton.textContent = supported ? 'Enter VR (WebXR Ready)' : 'WebXR (Quest / Emulator)';
});
vrButton.addEventListener('click', async () => {
  try {
    const active = await viewer.toggleWebXR();
    vrButton.textContent = active ? 'Exit VR' : 'Enter VR (WebXR Ready)';
  } catch (error) {
    hudStatus.textContent = error.message;
  }
});

await loadPresets();

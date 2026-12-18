import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { PointerLockControls } from 'three/addons/controls/PointerLockControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

export class SpatialViewer {
  constructor(container, { onTelemetry, onStatus, onSelectFurniture, onFurnitureTransform }) {
    this.container = container;
    this.onTelemetry = onTelemetry;
    this.onStatus = onStatus;
    this.onSelectFurniture = onSelectFurniture;
    this.onFurnitureTransform = onFurnitureTransform;
    this.raycaster = new THREE.Raycaster();
    this.pointer = new THREE.Vector2();
    this.furnitureNodes = new Map();

    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color('#0c1220');

    const w = container.clientWidth || 900;
    const h = container.clientHeight || 640;

    this.camera = new THREE.PerspectiveCamera(60, w / h, 0.08, 180);
    this.camera.position.set(6.5, 9.5, 16.5);

    this.renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
    this.renderer.setSize(w, h);
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.08;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.renderer.xr.enabled = true;
    container.appendChild(this.renderer.domElement);

    // Environment lighting
    const pmrem = new THREE.PMREMGenerator(this.renderer);
    this.scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    this.scene.environmentIntensity = 0.65;

    // VR Rig for WebXR locomotion (Meta Quest / mobile WebXR)
    this.xrRig = new THREE.Group();
    this.xrRig.add(this.camera);
    this.scene.add(this.xrRig);

    // Controls
    this.orbit = new OrbitControls(this.camera, this.renderer.domElement);
    this.orbit.enableDamping = true;
    this.orbit.target.set(6.5, 0.8, 6.2);

    this.fpsControls = new PointerLockControls(this.camera, this.renderer.domElement);
    this.navMode = 'orbit'; // 'orbit' | 'fps'
    this.viewMode = 'pbr'; // 'pbr' | 'splats'

    this.keys = new Set();
    this.touchMove = { fwd: false, back: false, left: false, right: false };

    this.pbrGroup = new THREE.Group();
    this.lightsGroup = new THREE.Group();
    this.splatGroup = new THREE.Group();
    this.splatGroup.visible = false;
    this.selectionHelper = new THREE.Box3Helper(new THREE.Box3(), new THREE.Color('#53e2c2'));
    this.selectionHelper.visible = false;
    this.scene.add(this.pbrGroup, this.lightsGroup, this.splatGroup, this.selectionHelper);
    this.transformMode = 'translate';
    this.dragState = null;

    // Subtle ground grid outside the apartment
    const grid = new THREE.GridHelper(32, 32, '#243047', '#172030');
    grid.position.set(6.5, -0.09, 6.2);
    this.scene.add(grid);

    this.loader = new GLTFLoader();
    this.sceneCenter = new THREE.Vector3(6.5, 0.8, 6.2);
    this.bounds = [13.0, 12.6];

    // Telemetry
    this._frames = 0;
    this._lastFpsTime = performance.now();
    this._lastFrameTime = performance.now();
    this._fps = 60;

    this._bindEvents();
    this.renderer.setAnimationLoop((t) => this._animate(t));
  }

  _bindEvents() {
    window.addEventListener('resize', () => this.resize());
    window.addEventListener('keydown', (e) => this.keys.add(e.code));
    window.addEventListener('keyup', (e) => this.keys.delete(e.code));

    this.renderer.domElement.addEventListener('click', (event) => {
      if (this.suppressPickClick) return;
      if (this.navMode === 'fps' && !this.renderer.xr.isPresenting) {
        this.fpsControls.lock();
        return;
      }
      if (this.viewMode === 'pbr' && this.navMode === 'orbit') this._pickFurniture(event);
    });
    this.renderer.domElement.addEventListener('dblclick', (event) => {
      if (this.viewMode === 'pbr' && this.navMode === 'orbit') this._pickFurniture(event, true);
    });
    this.renderer.domElement.addEventListener('pointerdown', (event) => this._beginFurnitureDrag(event));
    this.renderer.domElement.addEventListener('pointermove', (event) => this._moveFurnitureWithPointer(event));
    this.renderer.domElement.addEventListener('pointerup', () => this._endFurnitureDrag());
    this.renderer.domElement.addEventListener('pointercancel', () => this._endFurnitureDrag());

    this.fpsControls.addEventListener('lock', () => {
      this.onStatus?.('First-Person Active · WASD move · Shift sprint · ESC release cursor');
    });
    this.fpsControls.addEventListener('unlock', () => {
      if (this.navMode === 'fps') {
        this.onStatus?.('Click viewport to lock mouse for First-Person walkthrough');
      }
    });
  }

  resize() {
    const w = this.container.clientWidth || 900;
    const h = this.container.clientHeight || 640;
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(w, h);
  }

  setNavMode(mode) {
    this.navMode = mode;
    if (mode === 'fps') {
      this.orbit.enabled = false;
      this.camera.position.set(this.sceneCenter.x, 1.65, Math.min(this.bounds[1] - 0.8, this.sceneCenter.z + 2.0));
      this.camera.lookAt(this.sceneCenter.x, 1.55, this.sceneCenter.z - 2.0);
      this.onStatus?.('First-Person mode · Click 3D view & use WASD / Arrow keys');
    } else {
      if (document.pointerLockElement) document.exitPointerLock();
      this.orbit.enabled = true;
      this.resetCamera();
    }
  }

  setViewMode(mode) {
    this.viewMode = mode;
    this.pbrGroup.visible = mode === 'pbr';
    this.splatGroup.visible = mode === 'splats';
    this.selectionHelper.visible = mode === 'pbr' && Boolean(this.furnitureNodes.get(this.selectedFurnitureId));
  }

  setTouchMove(dir, active) {
    this.touchMove[dir] = active;
  }

  resetCamera() {
    const cx = this.bounds[0] * 0.5;
    const cz = this.bounds[1] * 0.5;
    this.sceneCenter.set(cx, 0.8, cz);
    this.camera.position.set(cx, Math.max(8.5, this.bounds[1] * 0.78), cz + Math.max(10.0, this.bounds[1] * 0.95));
    this.orbit.target.copy(this.sceneCenter);
    this.orbit.update();
  }

  flyToRoom(room) {
    this.camera.position.set(room.center.x, 1.65, room.center.y + 0.6);
    if (this.navMode === 'orbit') {
      this.orbit.target.set(room.center.x, 1.1, room.center.y - 1.2);
      this.orbit.update();
    } else {
      this.camera.lookAt(room.center.x, 1.45, room.center.y - 1.5);
    }
    this.onStatus?.(`Focused on ${room.name} (${room.area_sqm} m²)`);
  }

  async loadSynthesisResult(result) {
    this.bounds = result.scene_graph.bounds_meters || [13.0, 12.6];
    this.sceneCenter.set(this.bounds[0] * 0.5, 0.8, this.bounds[1] * 0.5);

    this._clearGroup(this.pbrGroup);
    this._clearGroup(this.lightsGroup);
    this._clearGroup(this.splatGroup);
    this.furnitureNodes.clear();

    // Base architectural lighting
    const hemi = new THREE.HemisphereLight('#fffaf0', '#2b3446', 0.85);
    const sun = new THREE.DirectionalLight('#fff6e5', 1.5);
    sun.position.set(this.bounds[0] + 6, 16, this.bounds[1] + 5);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    sun.shadow.camera.near = 1;
    sun.shadow.camera.far = 45;
    const span = Math.max(this.bounds[0], this.bounds[1]) + 4;
    sun.shadow.camera.left = -span;
    sun.shadow.camera.right = span;
    sun.shadow.camera.top = span;
    sun.shadow.camera.bottom = -span;
    this.lightsGroup.add(hemi, sun);

    for (const l of result.scene_graph.lights || []) {
      const pt = new THREE.PointLight(l.color || '#fff4e0', (l.intensity || 1.2) * 1.4, 9.5, 1.6);
      pt.position.set(l.position[0], l.position[1], l.position[2]);
      this.lightsGroup.add(pt);
    }

    // Load PBR GLB
    if (result.exports?.glb) {
      await new Promise((resolve, reject) => {
        this.loader.load(
          `${result.exports.glb}?t=${Date.now()}`,
          (gltf) => {
            const knownFurnitureIds = new Set((result.scene_graph.furniture || []).map((item) => item.id));
            gltf.scene.traverse((obj) => {
              if (obj.isMesh) {
                obj.castShadow = true;
                obj.receiveShadow = true;
                if (obj.material?.transparent) {
                  obj.material.depthWrite = false;
                }
              }
              if (obj.name?.startsWith('furn_')) {
                const furnitureId = obj.name.slice(5);
                if (knownFurnitureIds.has(furnitureId)) obj.userData.furnitureId = furnitureId;
              }
            });
            for (const item of result.scene_graph.furniture || []) {
              const object = gltf.scene.getObjectByName(`furn_${item.id}`);
              if (!object) continue;
              const bounds = new THREE.Box3().setFromObject(object);
              const pivot = new THREE.Group();
              pivot.position.copy(bounds.getCenter(new THREE.Vector3()));
              pivot.name = `edit_${item.id}`;
              gltf.scene.add(pivot);
              pivot.attach(object);
              pivot.userData.furnitureId = item.id;
              pivot.userData.baseSize = [...item.size];
              pivot.userData.basePosition = [...item.position];
              this.furnitureNodes.set(item.id, pivot);
              object.traverse((child) => { child.userData.furnitureId = item.id; });
            }
            this.pbrGroup.add(gltf.scene);
            resolve();
          },
          undefined,
          reject
        );
      });
    }

    // Load 3D Gaussian Splat PLY
    if (result.gaussian_splat?.ply_url) {
      await this._loadGaussianSplatPly(`${result.gaussian_splat.ply_url}?t=${Date.now()}`);
    }

    this.resetCamera();
  }

  _pickFurniture(event, enterEditMode = false) {
    const rect = this.renderer.domElement.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    this.pointer.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
    this.pointer.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;
    this.raycaster.setFromCamera(this.pointer, this.camera);
    const hits = this.raycaster.intersectObjects(this.pbrGroup.children, true);
    let furnitureId = null;
    for (const hit of hits) {
      let object = hit.object;
      while (object && object !== this.pbrGroup) {
        if (object.userData?.furnitureId) {
          furnitureId = object.userData.furnitureId;
          break;
        }
        object = object.parent;
      }
      if (furnitureId) break;
    }
    this.onSelectFurniture?.(furnitureId, enterEditMode);
  }

  setSelectedFurniture(furnitureId, enterEditMode = false) {
    this.selectedFurnitureId = furnitureId;
    this.editModeFurnitureId = enterEditMode ? furnitureId : null;
    const object = this.furnitureNodes.get(furnitureId);
    if (!object || this.viewMode !== 'pbr') {
      this.selectionHelper.visible = false;
      return;
    }
    this.selectionHelper.box.setFromObject(object);
    this.selectionHelper.visible = true;
    this.selectionHelper.updateMatrixWorld(true);
  }

  setTransformMode(mode) {
    if (!['translate', 'rotate', 'scale'].includes(mode)) return;
    this.transformMode = mode;
  }

  _eventRay(event) {
    const rect = this.renderer.domElement.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    this.pointer.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
    this.pointer.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;
    this.raycaster.setFromCamera(this.pointer, this.camera);
    return this.raycaster.ray;
  }

  _beginFurnitureDrag(event) {
    if (event.button !== 0 || this.viewMode !== 'pbr' || this.navMode !== 'orbit' || !this.editModeFurnitureId) return;
    const pivot = this.furnitureNodes.get(this.editModeFurnitureId);
    if (!pivot) return;
    const ray = this._eventRay(event);
    if (!ray || !this.raycaster.intersectObjects(pivot.children, true).length) return;
    this.suppressPickClick = true;
    const start = {
      pointerX: event.clientX,
      pointerY: event.clientY,
      position: pivot.position.clone(),
      rotationY: pivot.rotation.y,
      scale: pivot.scale.clone(),
    };
    if (this.transformMode === 'translate') {
      const plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), -pivot.position.y);
      const hit = ray.intersectPlane(plane, new THREE.Vector3());
      if (!hit) return;
      start.offset = pivot.position.clone().sub(hit);
      start.plane = plane;
    } else if (this.transformMode === 'rotate') {
      const center = pivot.getWorldPosition(new THREE.Vector3()).project(this.camera);
      const rect = this.renderer.domElement.getBoundingClientRect();
      start.centerX = rect.left + (center.x + 1) * rect.width / 2;
      start.centerY = rect.top + (1 - center.y) * rect.height / 2;
      start.pointerAngle = Math.atan2(event.clientY - start.centerY, event.clientX - start.centerX);
    }
    this.dragState = { pointerId: event.pointerId, pivot, start };
    this.orbit.enabled = false;
    this.renderer.domElement.setPointerCapture(event.pointerId);
    event.preventDefault();
  }

  _moveFurnitureWithPointer(event) {
    if (!this.dragState || event.pointerId !== this.dragState.pointerId) return;
    const { pivot, start } = this.dragState;
    const deltaY = event.clientY - start.pointerY;
    if (this.transformMode === 'translate') {
      const ray = this._eventRay(event);
      const hit = ray?.intersectPlane(start.plane, new THREE.Vector3());
      if (hit) {
        pivot.position.x = hit.x + start.offset.x;
        pivot.position.z = hit.z + start.offset.z;
      }
    } else if (this.transformMode === 'rotate') {
      const angle = Math.atan2(event.clientY - start.centerY, event.clientX - start.centerX);
      let deltaAngle = angle - start.pointerAngle;
      if (deltaAngle > Math.PI) deltaAngle -= Math.PI * 2;
      if (deltaAngle < -Math.PI) deltaAngle += Math.PI * 2;
      pivot.rotation.y = start.rotationY + deltaAngle;
    } else if (this.transformMode === 'scale') {
      const factor = Math.max(0.1, Math.min(4, 1 - deltaY * 0.01));
      pivot.scale.copy(start.scale).multiplyScalar(factor);
    }
    this.selectionHelper.box.setFromObject(pivot);
    this.selectionHelper.updateMatrixWorld(true);
    this.onFurnitureTransform?.(this.selectedFurnitureId, pivot);
  }

  _endFurnitureDrag() {
    if (!this.dragState) return;
    const { pointerId } = this.dragState;
    this.dragState = null;
    this.orbit.enabled = this.navMode === 'orbit';
    if (this.renderer.domElement.hasPointerCapture(pointerId)) this.renderer.domElement.releasePointerCapture(pointerId);
    window.setTimeout(() => { this.suppressPickClick = false; }, 250);
  }
  async _loadGaussianSplatPly(url) {
    try {
      const res = await fetch(url);
      const text = await res.text();
      const headerEnd = text.indexOf('end_header');
      if (headerEnd === -1) return;
      const body = text.slice(headerEnd + 'end_header'.length).trim();
      if (!body) return;
      const lines = body.split(/\r?\n/);

      const positions = new Float32Array(lines.length * 3);
      const colors = new Float32Array(lines.length * 3);
      const shC0 = 0.28209479177387814;

      let count = 0;
      for (const line of lines) {
        const parts = line.trim().split(/\s+/);
        if (parts.length < 9) continue;
        const x = parseFloat(parts[0]);
        const y = parseFloat(parts[1]);
        const z = parseFloat(parts[2]);
        const dc0 = parseFloat(parts[6]);
        const dc1 = parseFloat(parts[7]);
        const dc2 = parseFloat(parts[8]);
        positions[count * 3] = x;
        positions[count * 3 + 1] = y;
        positions[count * 3 + 2] = z;
        colors[count * 3] = Math.min(1, Math.max(0, 0.5 + shC0 * dc0));
        colors[count * 3 + 1] = Math.min(1, Math.max(0, 0.5 + shC0 * dc1));
        colors[count * 3 + 2] = Math.min(1, Math.max(0, 0.5 + shC0 * dc2));
        count++;
      }

      const geo = new THREE.BufferGeometry();
      geo.setAttribute('position', new THREE.BufferAttribute(positions.subarray(0, count * 3), 3));
      geo.setAttribute('color', new THREE.BufferAttribute(colors.subarray(0, count * 3), 3));

      const mat = new THREE.ShaderMaterial({
        vertexColors: true,
        transparent: true,
        depthWrite: false,
        uniforms: { uPointSize: { value: 22.0 } },
        vertexShader: `
          varying vec3 vColor;
          uniform float uPointSize;
          void main() {
            vColor = color;
            vec4 mv = modelViewMatrix * vec4(position, 1.0);
            gl_PointSize = clamp(uPointSize / max(-mv.z, 0.5), 2.0, 18.0);
            gl_Position = projectionMatrix * mv;
          }
        `,
        fragmentShader: `
          varying vec3 vColor;
          void main() {
            vec2 d = gl_PointCoord - vec2(0.5);
            float r2 = dot(d, d);
            float alpha = exp(-r2 * 10.0);
            if (alpha < 0.05) discard;
            gl_FragColor = vec4(vColor, alpha * 0.92);
          }
        `,
      });
      this.splatGroup.add(new THREE.Points(geo, mat));
    } catch (err) {
      console.warn('Splat PLY load warning:', err);
    }
  }

  async checkWebXRSupport() {
    if (!('xr' in navigator)) return false;
    try {
      return await navigator.xr.isSessionSupported('immersive-vr');
    } catch {
      return false;
    }
  }

  async toggleWebXR() {
    if (!('xr' in navigator)) {
      throw new Error('WebXR API unavailable in this browser. Use Meta Quest Browser or a WebXR emulator.');
    }
    const currentSession = this.renderer.xr.getSession();
    if (currentSession) {
      await currentSession.end();
      return false;
    }
    const session = await navigator.xr.requestSession('immersive-vr', {
      optionalFeatures: ['local-floor', 'bounded-floor', 'hand-tracking'],
    });
    this.xrRig.position.set(this.sceneCenter.x, 0.0, this.sceneCenter.z + 1.5);
    await this.renderer.xr.setSession(session);
    return true;
  }

  _clearGroup(group) {
    while (group.children.length > 0) {
      const child = group.children[0];
      group.remove(child);
      child.traverse?.((obj) => {
        obj.geometry?.dispose?.();
        if (Array.isArray(obj.material)) obj.material.forEach((m) => m.dispose?.());
        else obj.material?.dispose?.();
      });
    }
  }

  _animate(now) {
    const dt = Math.min(0.05, (now - this._lastFrameTime) / 1000.0);
    this._lastFrameTime = now;

    if (this.renderer.xr.isPresenting) {
      // Meta Quest controller thumbstick locomotion inside WebXR
      const session = this.renderer.xr.getSession();
      if (session) {
        for (const src of session.inputSources) {
          const gp = src.gamepad;
          if (!gp || gp.axes.length < 4) continue;
          const ax = gp.axes[2];
          const az = gp.axes[3];
          if (Math.abs(ax) > 0.15 || Math.abs(az) > 0.15) {
            const forward = new THREE.Vector3();
            this.camera.getWorldDirection(forward);
            forward.y = 0;
            forward.normalize();
            const right = new THREE.Vector3().crossVectors(forward, new THREE.Vector3(0, 1, 0)).normalize();
            this.xrRig.position.addScaledVector(forward, -az * dt * 2.6);
            this.xrRig.position.addScaledVector(right, ax * dt * 2.6);
          }
        }
      }
    } else if (this.navMode === 'fps') {
      const speed = (this.keys.has('ShiftLeft') || this.keys.has('ShiftRight')) ? 5.2 : 2.8;
      let moveF = 0;
      let moveR = 0;
      if (this.keys.has('KeyW') || this.keys.has('ArrowUp') || this.touchMove.fwd) moveF += 1;
      if (this.keys.has('KeyS') || this.keys.has('ArrowDown') || this.touchMove.back) moveF -= 1;
      if (this.keys.has('KeyD') || this.keys.has('ArrowRight') || this.touchMove.right) moveR += 1;
      if (this.keys.has('KeyA') || this.keys.has('ArrowLeft') || this.touchMove.left) moveR -= 1;

      if (moveF !== 0) this.fpsControls.moveForward(moveF * speed * dt);
      if (moveR !== 0) this.fpsControls.moveRight(moveR * speed * dt);
      this.camera.position.y = 1.65;
    } else {
      this.orbit.update();
    }

    this.renderer.render(this.scene, this.camera);

    this._frames++;
    if (now - this._lastFpsTime >= 500) {
      this._fps = Math.round((this._frames * 1000) / (now - this._lastFpsTime));
      this._frames = 0;
      this._lastFpsTime = now;
      this.onTelemetry?.({
        fps: this._fps,
        pos: [
          this.camera.position.x.toFixed(1),
          this.camera.position.y.toFixed(1),
          this.camera.position.z.toFixed(1),
        ],
      });
    }
  }
}

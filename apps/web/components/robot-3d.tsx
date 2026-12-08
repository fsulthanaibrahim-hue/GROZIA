'use client';

/**
 * GROZIA's 3D robot companion (Three.js via React Three Fiber). Loaded on demand by the floating assistant.
 *
 * Model: built in code from separate parts on a joint hierarchy (pelvis > hips > knees > ankles; waist > neck > head;
 * shoulders > elbows > wrists), so every joint turns on its own like a skeleton. White clear-coated shell, brushed
 * silver joints, a black glass face screen with glowing blue eyes, blue lights on chest, ears and antennas. Lit by a
 * procedural studio environment (no texture files), with a soft contact shadow.
 *
 * Animation: a small state machine - idle, walk, run, wave, greet, listen, think, respond, happy. Each state is a pose
 * over time; states cross-fade through eased weights, so changes never jump. Blinking runs on its own random timer.
 * Closed chat: it roams a small strip in the corner (see Animator). Open: greet (wave, head tilt, happy eyes), then
 * follows the chat - listen while the user types, think while waiting, small gestures while the answer
 * streams in, a happy nod when it is done.
 *
 * Performance: one small canvas, ~60 meshes sharing a handful of geometries and materials, no shadow maps, no
 * post-processing. Rendering stops when the tab is hidden; with reduced motion it renders only when the state changes.
 */
import { useEffect, useMemo, useRef } from 'react';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import * as THREE from 'three';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';
import { RoundedBoxGeometry } from 'three/examples/jsm/geometries/RoundedBoxGeometry.js';
import type { ChatActivity } from '@/lib/robot';

type Action = 'idle' | 'walk' | 'run' | 'wave' | 'greet' | 'listen' | 'think' | 'respond' | 'happy';
const ACTIONS: Action[] = ['idle', 'walk', 'run', 'wave', 'greet', 'listen', 'think', 'respond', 'happy'];

const FIELDS = ['bodyY', 'sway', 'torsoX', 'torsoY', 'torsoZ', 'headX', 'headY', 'headZ', 'lShX', 'lShZ', 'lElb', 'lWr',
  'rShX', 'rShZ', 'rElb', 'rWr', 'lHip', 'lKnee', 'lAnk', 'rHip', 'rKnee', 'rAnk', 'eyeX', 'eyeY', 'happy', 'mouth', 'core'] as const;
type Field = typeof FIELDS[number];
type Pose = Record<Field, number>;

/** Arms hang slightly away from the body with soft elbows; everything else neutral. */
const base = (): Pose => {
  const p = Object.fromEntries(FIELDS.map(f => [f, 0])) as Pose;
  p.lShZ = -0.1; p.rShZ = 0.1; p.lElb = -0.18; p.rElb = -0.18; p.core = 0.6;
  return p;
};

/** Knee bend k with the foot kept flat (thigh forward, ankle back). */
function bend(p: Pose, side: 'l' | 'r', k: number) {
  p[`${side}Knee`] += k; p[`${side}Hip`] -= k * 0.5; p[`${side}Ank`] -= k * 0.5;
}

// ---- poses (radians; head +X looks down, +Y turns to screen-right; arms: -X swings forward; legs: -X steps forward)

function idlePose(t: number, attentive: boolean): Pose {
  const p = base();
  const shift = Math.sin(t * 0.7);                       // weight moves from one leg to the other
  p.sway = 0.022 * shift; p.torsoZ = -0.035 * shift;
  bend(p, 'l', 0.09 * Math.max(0, shift)); bend(p, 'r', 0.09 * Math.max(0, -shift));
  p.torsoX = 0.02 * Math.sin(t * 1.6);                   // breathing
  p.bodyY = 0.006 * Math.sin(t * 1.6);
  const look = 0.5 * Math.sin(t * 0.37) + 0.32 * Math.sin(t * 0.83 + 1.3);   // looks around, slowly
  p.headY = (attentive ? 0.1 : 0.42) * look;
  p.headX = -0.04 + 0.04 * Math.sin(t * 0.51);
  p.headZ = 0.05 * Math.sin(t * 0.29);
  p.eyeX = attentive ? 0.15 * look : 0.6 * look; p.eyeY = 0.1 * Math.sin(t * 0.43);
  p.lShX = 0.06 * Math.sin(t * 1.6); p.rShX = -0.06 * Math.sin(t * 1.6 + 0.6);
  p.lElb += 0.05 * Math.sin(t * 1.1); p.rElb += 0.05 * Math.sin(t * 1.3 + 1);
  return p;
}

/** Walk cycle at gait phase ph (radians; one turn = two steps). amp < 1 shortens the stride (starting, stopping,
 *  stepping round on the spot) so the feet always match the ground speed. */
function walkPose(ph: number, amp: number): Pose {
  const p = base();
  const s = Math.sin(ph), c = Math.cos(ph);
  const lift = 0.3 + 0.7 * amp;
  p.lHip = -0.3 * amp * s; p.rHip = 0.3 * amp * s;
  p.lKnee = 0.55 * lift * Math.max(0, c) + 0.06; p.rKnee = 0.55 * lift * Math.max(0, -c) + 0.06;   // the swinging leg lifts its foot
  p.lAnk = 0.25 * amp * s - 0.1 * lift * Math.max(0, c); p.rAnk = -0.25 * amp * s - 0.1 * lift * Math.max(0, -c);
  p.lShX = 0.38 * amp * s; p.rShX = -0.38 * amp * s;     // arms swing against the legs
  p.lElb = -0.35 - 0.12 * Math.max(0, -s); p.rElb = -0.35 - 0.12 * Math.max(0, s);
  p.bodyY = lift * (0.016 * (Math.cos(2 * ph) + 1) / 2 - 0.012);   // a small bounce, highest as the legs pass
  p.torsoY = 0.07 * amp * s; p.headY = -0.07 * amp * s;  // shoulders counter-rotate, head stays steady
  p.torsoX = 0.05 * amp; p.sway = 0.015 * s; p.torsoZ = -0.02 * s;
  return p;
}

/** Tiny running steps: quick, short strides, knees high, elbows bent, leaning forward, a springier bounce. */
function runPose(ph: number, amp: number): Pose {
  const p = base();
  const s = Math.sin(ph), c = Math.cos(ph);
  p.lHip = -0.32 * amp * s - 0.1; p.rHip = 0.32 * amp * s - 0.1;
  p.lKnee = 0.95 * Math.max(0, c) + 0.22; p.rKnee = 0.95 * Math.max(0, -c) + 0.22;
  p.lAnk = 0.2 * amp * s - 0.3 * Math.max(0, c) - 0.1; p.rAnk = -0.2 * amp * s - 0.3 * Math.max(0, -c) - 0.1;
  p.lShX = 0.55 * amp * s; p.rShX = -0.55 * amp * s;
  p.lElb = -1.25 - 0.15 * Math.max(0, -s); p.rElb = -1.25 - 0.15 * Math.max(0, s);
  p.bodyY = 0.032 * Math.abs(Math.cos(ph)) - 0.035;     // bent knees sit it lower; up at each push-off
  p.torsoX = 0.15; p.headX = -0.11;                      // lean in, eyes ahead
  p.torsoY = 0.09 * amp * s; p.headY = -0.09 * amp * s;
  p.sway = 0.012 * s; p.torsoZ = -0.025 * s; p.core = 0.9;
  return p;
}

function greetPose(t: number): Pose {
  const p = idlePose(t, true);
  p.rShZ = 2.45 + 0.22 * Math.sin(t * 8.5);              // arm up, waving from the shoulder and wrist
  p.rShX = -0.25; p.rElb = -0.55; p.rWr = 0.35 * Math.sin(t * 8.5 + 0.6);
  p.lShZ = -0.22; p.lElb = -0.35;
  p.headZ = -0.17; p.headX = -0.1; p.headY = 0.05; p.eyeX = 0;
  p.torsoZ = -0.06; p.happy = 1;
  return p;
}

function listenPose(t: number): Pose {
  const p = idlePose(t, true);
  p.headZ = 0.22; p.headX = 0.03 + 0.03 * Math.sin(t * 2.1);   // tilted, small "mm-hm" nods
  p.headY = 0.06;
  p.torsoX = 0.07;                                        // leaning in
  p.lShZ = -0.55; p.lShX = -0.25; p.lElb = -1.75;         // hand raised by the ear
  p.eyeX = 0; p.eyeY = 0.1;
  return p;
}

function thinkPose(t: number): Pose {
  const p = idlePose(t, true);
  p.rShX = -0.95; p.rShZ = 0.32; p.rElb = -1.95; p.rWr = 0.15 * Math.sin(t * 6);   // hand at the chin, tapping
  p.lShX = -0.45; p.lShZ = 0.3; p.lElb = -1.35;           // other arm folded across
  p.headX = -0.16; p.headY = 0.22 + 0.08 * Math.sin(t * 0.9); p.headZ = 0.1;       // looking up and aside
  p.eyeX = 0.5 * Math.sin(t * 1.4); p.eyeY = 0.7;
  p.core = 0.6 + 0.4 * (0.5 + 0.5 * Math.sin(t * 5));
  return p;
}

function respondPose(t: number): Pose {
  const p = idlePose(t, true);
  p.lShX = -0.28; p.rShX = -0.28; p.lShZ = -0.2; p.rShZ = 0.2;
  p.lElb = -0.95 + 0.28 * Math.sin(t * 3.1); p.rElb = -0.95 + 0.28 * Math.sin(t * 3.7 + 1.2);   // explaining hands
  p.lWr = 0.2 * Math.sin(t * 2.3); p.rWr = -0.2 * Math.sin(t * 2.9);
  p.headX = 0.05 * Math.sin(t * 2.4); p.headY = 0.09 * Math.sin(t * 1.3); p.eyeX = 0;
  p.mouth = 1; p.core = 1;
  return p;
}

function happyPose(t: number, since: number): Pose {
  const p = idlePose(t, true);
  const hop = Math.max(0, Math.sin(Math.min(1, since / 0.55) * Math.PI));    // one small hop
  p.bodyY = 0.07 * hop; bend(p, 'l', 0.25 * (1 - hop) * Math.min(1, since * 3)); bend(p, 'r', 0.25 * (1 - hop) * Math.min(1, since * 3));
  p.lShZ = -0.65; p.rShZ = 0.65; p.lElb = -0.7; p.rElb = -0.7;
  p.headX = 0.12 * Math.sin(since * 7) * Math.exp(-since * 1.2);            // a gentle nod
  p.headZ = -0.06; p.happy = 1; p.core = 1; p.eyeX = 0;
  return p;
}

// ---- roaming inside its strip (world units; the orthographic camera maps them 1:1 to screen pixels via zoom)
const CYCLE = 0.55;            // ground covered per gait cycle (two steps): phase speed = v / CYCLE, so feet never slide
const WALK_SPEED = 0.55;       // = 1 cycle per second
const RUN_SPEED = 1.15;        // ~2.1 cycles per second: quick tiny steps
const ACCEL = 1.8;             // speeding up / slowing down, units/s^2
const BRAKE = 7;               // stopping when the chat opens or the pointer arrives
const MAX_TRIP = 2.4;          // "a few steps" per trip
const VIEW_H = 2.45;           // world units visible vertically: feet to antenna tips, with headroom for the hop
const EDGE_PX = 26;            // the robot's centre at home, in px from the strip's right edge (matches the hit target)
const TURNED = 0.08;           // radians: close enough to the wanted heading

// ---- assets

function radialTexture(inner: string, outer: string) {
  const c = document.createElement('canvas');
  c.width = c.height = 64;
  const g = c.getContext('2d')!;
  const grad = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  grad.addColorStop(0, inner); grad.addColorStop(1, outer);
  g.fillStyle = grad; g.fillRect(0, 0, 64, 64);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function useAssets() {
  const assets = useMemo(() => {
    const glowTex = radialTexture('rgba(255,255,255,1)', 'rgba(255,255,255,0)');
    const M = {
      shell: new THREE.MeshPhysicalMaterial({ color: '#f3f5f8', metalness: 0.08, roughness: 0.3, clearcoat: 0.9, clearcoatRoughness: 0.12 }),
      silver: new THREE.MeshStandardMaterial({ color: '#b9c1cb', metalness: 0.95, roughness: 0.24 }),
      dark: new THREE.MeshStandardMaterial({ color: '#2a3039', metalness: 0.7, roughness: 0.32 }),   // gunmetal
      screen: new THREE.MeshPhysicalMaterial({ color: '#040507', metalness: 0.2, roughness: 0.1, clearcoat: 1, clearcoatRoughness: 0.04 }),
      blue: new THREE.MeshBasicMaterial({ color: '#5fb8ff', toneMapped: false }),   // blue lights (brand accent)
      iris: new THREE.MeshBasicMaterial({ color: '#06213a', toneMapped: false }),
      pupil: new THREE.MeshBasicMaterial({ color: '#e6f2ff', toneMapped: false }),
      core: new THREE.MeshBasicMaterial({ color: '#8fcaff', toneMapped: false, transparent: true }),
      glow: new THREE.MeshBasicMaterial({ map: glowTex, color: '#3a8bff', transparent: true, opacity: 0.85, blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false }),
      shadow: new THREE.MeshBasicMaterial({ map: glowTex, color: '#000000', transparent: true, opacity: 0.32, depthWrite: false }),
    };
    const G = {
      sphere: new THREE.SphereGeometry(1, 40, 28),
      small: new THREE.SphereGeometry(1, 20, 14),
      visor: new THREE.SphereGeometry(1, 48, 32, Math.PI / 2 - 0.78, 1.56, Math.PI / 2 - 0.45, 0.86),
      upperArm: new THREE.CapsuleGeometry(0.06, 0.12, 6, 16),
      foreArm: new THREE.CapsuleGeometry(0.053, 0.1, 6, 16),
      thigh: new THREE.CapsuleGeometry(0.064, 0.13, 6, 16),
      shin: new THREE.CapsuleGeometry(0.078, 0.11, 6, 16),
      thumb: new THREE.CapsuleGeometry(0.022, 0.04, 4, 8),
      foot: new RoundedBoxGeometry(0.15, 0.085, 0.25, 4, 0.04),
      footStrip: new THREE.BoxGeometry(0.1, 0.012, 0.012),
      ring: new THREE.TorusGeometry(0.062, 0.017, 12, 40),
      arc: new THREE.TorusGeometry(0.055, 0.017, 10, 28, Math.PI),
      disc: new THREE.CircleGeometry(1, 32),
      ear: new THREE.CylinderGeometry(0.1, 0.1, 0.07, 32),
      earRing: new THREE.TorusGeometry(0.068, 0.012, 10, 32),
      neck: new THREE.CylinderGeometry(0.065, 0.075, 0.12, 24),
      collar: new THREE.TorusGeometry(0.11, 0.025, 12, 32),
      antenna: new THREE.CylinderGeometry(0.011, 0.014, 0.2, 10),
      mouth: new THREE.CapsuleGeometry(0.012, 0.055, 4, 8),
      plane: new THREE.PlaneGeometry(1, 1),
    };
    return { M, G, glowTex };
  }, []);
  useEffect(() => () => {
    Object.values(assets.M).forEach(m => m.dispose());
    Object.values(assets.G).forEach(g => g.dispose());
    assets.glowTex.dispose();
  }, [assets]);
  return assets;
}

/** Studio lighting for reflections, generated from three's RoomEnvironment (no image files). Returns its cleanup. */
function applyStudio(gl: THREE.WebGLRenderer, scene: THREE.Scene) {
  const pmrem = new THREE.PMREMGenerator(gl);
  const env = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  Object.assign(scene, { environment: env, environmentIntensity: 0.85 });
  return () => { Object.assign(scene, { environment: null }); env.dispose(); pmrem.dispose(); };
}

function Environment() {
  const gl = useThree(s => s.gl);
  const scene = useThree(s => s.scene);
  useEffect(() => applyStudio(gl, scene), [gl, scene]);
  return null;
}

// head geometry: an ellipsoid; eyes sit on its surface, facing outwards
const HEAD_R = 0.42, HEAD_S = new THREE.Vector3(1, 0.86, 0.9);
function onHead(azimuth: number, elevation: number, lift = 1.02) {
  const d = new THREE.Vector3(Math.sin(azimuth) * Math.cos(elevation), Math.sin(elevation), Math.cos(azimuth) * Math.cos(elevation));
  const pos = new THREE.Vector3(d.x * HEAD_S.x, d.y * HEAD_S.y, d.z * HEAD_S.z).multiplyScalar(HEAD_R * lift);
  const n = new THREE.Vector3(d.x / HEAD_S.x, d.y / HEAD_S.y, d.z / HEAD_S.z).normalize();
  const q = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 0, 1), n);
  return { pos, q };
}

type Parts = { A: ReturnType<typeof useAssets> };

function Eye({ side, at, A }: { side: 'l' | 'r'; at: { pos: THREE.Vector3; q: THREE.Quaternion } } & Parts) {
  const { M, G } = A;
  return (
    <group position={at.pos} quaternion={at.q}>
      <mesh geometry={G.plane} material={M.glow} scale={0.25} position={[0, 0, 0.002]} />
      <group name={`${side}EyeLook`}>
        <group name={`${side}EyeRing`}>
          <mesh geometry={G.disc} material={M.iris} scale={0.05} position={[0, 0, 0.004]} />
          <mesh geometry={G.ring} material={M.blue} position={[0, 0, 0.008]} />
          <mesh geometry={G.disc} material={M.pupil} scale={0.016} position={[0.014, 0.014, 0.012]} />
        </group>
        {/* happy eyes: two glowing arcs */}
        <group name={`${side}EyeArc`} position={[0, -0.02, 0.008]}>
          <mesh geometry={G.arc} material={M.blue} />
        </group>
      </group>
    </group>
  );
}

/** Shoulder > upper arm > elbow > forearm > wrist > hand. */
function Arm({ side, A }: { side: 'l' | 'r' } & Parts) {
  const { M, G } = A;
  const x = side === 'l' ? -0.335 : 0.335;
  return (
    <group name={`${side}Sh`} position={[x, 0.47, 0]}>
      <mesh geometry={G.small} material={M.silver} scale={0.085} />
      <mesh geometry={G.upperArm} material={M.shell} position={[0, -0.13, 0]} />
      <group name={`${side}Elb`} position={[0, -0.255, 0]}>
        <mesh geometry={G.small} material={M.silver} scale={0.058} />
        <mesh geometry={G.foreArm} material={M.dark} position={[0, -0.1, 0]} />
        <group name={`${side}Wr`} position={[0, -0.2, 0]}>
          <mesh geometry={G.small} material={M.dark} scale={[0.066, 0.078, 0.056]} position={[0, -0.03, 0]} />
          <mesh geometry={G.thumb} material={M.dark} position={[side === 'l' ? 0.05 : -0.05, -0.015, 0.03]} rotation={[0.4, 0, side === 'l' ? -0.6 : 0.6]} />
        </group>
      </group>
    </group>
  );
}

/** Hip > thigh > knee > shin > ankle > foot. */
function Leg({ side, A }: { side: 'l' | 'r' } & Parts) {
  const { M, G } = A;
  const x = side === 'l' ? -0.115 : 0.115;
  return (
    <group name={`${side}Hip`} position={[x, -0.03, 0]}>
      <mesh geometry={G.small} material={M.silver} scale={0.075} />
      <mesh geometry={G.thigh} material={M.dark} position={[0, -0.125, 0]} />
      <group name={`${side}Knee`} position={[0, -0.26, 0]}>
        <mesh geometry={G.small} material={M.silver} scale={0.07} />
        <mesh geometry={G.shin} material={M.shell} position={[0, -0.12, 0]} />
        <group name={`${side}Ank`} position={[0, -0.25, 0]}>
          <mesh geometry={G.foot} material={M.shell} position={[0, -0.03, 0.04]} />
          <mesh geometry={G.footStrip} material={M.blue} position={[0, 0.005, 0.16]} />
        </group>
      </group>
    </group>
  );
}


/**
 * The robot's motion: state machine, cross-fades, roaming and blinking, applied to the named joints each frame.
 *
 * Roaming (chat closed, motion allowed): rest a few seconds (breathing, looking around, blinking, now and then a wave),
 * pick a spot a few steps away inside the strip, turn towards it stepping on the spot, walk there (sometimes a quick
 * run of tiny steps), slow down, turn back to face the user, rest again. Speed ramps up and down and the gait phase
 * advances with the distance covered, so the feet never slide. Opening the chat or pointing at the robot stops it
 * where it is, facing the user; after the chat closes it idles a few seconds before wandering again.
 */
type Roam = 'rest' | 'turn' | 'go' | 'face';

class Animator {
  t = 0;
  action: Action = 'idle';
  until = 0;
  since = 0;
  weights: Record<Action, number> = { idle: 1, walk: 0, run: 0, wave: 0, greet: 0, listen: 0, think: 0, respond: 0, happy: 0 };
  // roaming
  roam: Roam = 'rest';
  restUntil = 4 + Math.random() * 3;
  waveAt = Infinity;
  gait: 'walk' | 'run' = 'walk';
  target = 0;
  dir = 1;
  v = 0;
  x = 0;
  yaw = 0;
  yawTarget = 0;
  phase = 0;
  // strip geometry
  bound = 0;
  zoom = 1;
  fitW = 0;
  fitH = 0;
  lastPx = NaN;
  // blinking
  nextBlink = 1.5;
  blinkT = -1;
  prevOpen = false;
  prevActivity: ChatActivity = 'idle';
  j: Record<string, THREE.Object3D | undefined> = {};
  coreMat: THREE.MeshBasicMaterial | null = null;
  shown: Action | null = null;
  onAction?: (a: Action) => void;
  onMove?: (dxPx: number) => void;

  constructor(root: THREE.Object3D) {
    root.traverse(o => { if (o.name) this.j[o.name] = o; });
    const core = this.j.core as THREE.Mesh | undefined;
    if (core) this.coreMat = core.material as THREE.MeshBasicMaterial;
  }

  /** Scale the orthographic camera so the robot is always fully visible at the strip's height, and work out how far
   *  it may walk. Home is the right end of the strip. */
  fit(camera: THREE.Camera, w: number, h: number) {
    if (w === this.fitW && h === this.fitH) return;
    const first = this.fitW === 0;
    this.fitW = w; this.fitH = h;
    this.zoom = Math.max(1, h / VIEW_H);
    const cam = camera as THREE.OrthographicCamera;
    if (cam.isOrthographicCamera) { cam.zoom = this.zoom; cam.updateProjectionMatrix(); }
    this.bound = Math.max(0, w / 2 / this.zoom - EDGE_PX / this.zoom);
    this.x = first ? this.bound : Math.min(this.bound, Math.max(-this.bound, this.x));
    this.target = Math.min(this.bound, Math.max(-this.bound, this.target));
    this.lastPx = NaN;
  }

  /** Tell the page which state is playing (only when it changes). */
  report() {
    if (this.action !== this.shown) { this.shown = this.action; this.onAction?.(this.action); }
  }

  /** Choose the next spot: a few steps away, inside the strip, drifting back towards home when far from it. */
  private plan(t: number) {
    const span = 2 * this.bound;
    if (span < 0.9) { this.restUntil = t + 5; return; }        // no room to walk: just idle
    let to = this.x;
    for (let i = 0; i < 8; i++) {
      to = this.x < 0 && Math.random() < 0.45 ? this.bound - Math.random() * 0.6 : -this.bound + Math.random() * span;
      to = this.x + Math.max(-MAX_TRIP, Math.min(MAX_TRIP, to - this.x));
      if (Math.abs(to - this.x) >= Math.min(0.7, span * 0.4)) break;
    }
    this.target = Math.min(this.bound, Math.max(-this.bound, to));
    this.dir = this.target >= this.x ? 1 : -1;
    this.gait = Math.abs(this.target - this.x) > 1.1 && Math.random() < 0.3 ? 'run' : 'walk';
    this.yawTarget = this.dir * Math.PI / 2;
    this.roam = 'turn';
  }

  step(rawDt: number, open: boolean, activity: ChatActivity, reduced: boolean, hover: boolean) {
    this.report();
    const dt = reduced ? 0 : Math.min(rawDt, 0.05);
    this.t += dt;
    const t = this.t;

    // events: the chat just opened -> greet; an answer just finished -> happy; the chat closed -> idle a while
    if (open && !this.prevOpen) { this.action = 'greet'; this.until = t + 2.4; this.since = t; }
    if (!open && this.prevOpen) { this.roam = 'rest'; this.restUntil = t + 3 + Math.random() * 2.5; this.waveAt = Infinity; }
    // (a short answer can arrive in one piece, so thinking -> done counts as finished too)
    if ((this.prevActivity === 'responding' || this.prevActivity === 'thinking') && (activity === 'idle' || activity === 'listening')) { this.action = 'happy'; this.until = t + 1.7; this.since = t; }
    this.prevOpen = open; this.prevActivity = activity;
    const transient = (this.action === 'greet' || this.action === 'happy' || this.action === 'wave') && t < this.until;

    // roaming
    if (open || hover || reduced) {
      // stop where it stands and face the user
      this.v = Math.max(0, this.v - BRAKE * dt);
      this.yawTarget = 0;
      if (this.roam !== 'rest') this.roam = 'rest';
      this.restUntil = Math.max(this.restUntil, t + 1.5);
      this.waveAt = Infinity;
    } else if (this.roam === 'rest') {
      this.yawTarget = 0;
      if (!transient && t > this.waveAt) { this.action = 'wave'; this.until = t + 1.9; this.since = t; this.waveAt = Infinity; }
      else if (!transient && t > this.restUntil) this.plan(t);
    } else if (this.roam === 'turn') {
      if (Math.abs(this.yaw - this.yawTarget) < TURNED) this.roam = 'go';
    } else if (this.roam === 'go') {
      const rem = (this.target - this.x) * this.dir;
      const top = this.gait === 'run' ? RUN_SPEED : WALK_SPEED;
      this.v = Math.max(0, Math.min(this.v + ACCEL * dt, top, Math.sqrt(2 * ACCEL * Math.max(0, rem))));
      if (rem <= 0.004) { this.v = 0; this.roam = 'face'; this.yawTarget = 0; }
    } else if (Math.abs(this.yaw) < TURNED) {               // 'face': turned back to the user
      this.roam = 'rest';
      this.restUntil = t + 3.5 + Math.random() * 4.5;
      this.waveAt = Math.random() < 0.3 ? t + 0.8 + Math.random() * 1.2 : Infinity;
    }
    this.x = Math.min(this.bound, Math.max(-this.bound, this.x + this.dir * this.v * dt));
    // turn smoothly (an eased approach; going from one side to the other swings through facing the user)
    this.yaw += (this.yawTarget - this.yaw) * (reduced ? 1 : 1 - Math.exp(-dt * 6));

    // gait: phase follows the distance covered; stepping on the spot while turning
    const turning = Math.abs(this.yawTarget - this.yaw) > TURNED;
    const hz = Math.max(turning ? 1.1 : 0.9, this.v / CYCLE);
    this.phase += Math.PI * 2 * hz * dt;
    const amp = Math.max(turning ? 0.3 : 0, Math.min(1, this.v / (CYCLE * hz)));
    const moving = this.v > 0.03 || turning;

    // which state now
    if (!transient) {
      if (open) this.action = activity === 'listening' ? 'listen' : activity === 'thinking' ? 'think' : activity === 'responding' ? 'respond' : 'idle';
      else if (moving) this.action = this.roam === 'go' && this.gait === 'run' ? 'run' : 'walk';
      else this.action = 'idle';
    }

    // cross-fade the state weights (instant when motion is reduced)
    const k = reduced ? 1 : 1 - Math.exp(-dt * 5.5);
    let sum = 0;
    for (const a of ACTIONS) { this.weights[a] += ((a === this.action ? 1 : 0) - this.weights[a]) * k; sum += this.weights[a]; }
    const get = (a: Action): Pose => {
      if (a === 'idle') return idlePose(t, open || hover);
      if (a === 'walk') return walkPose(this.phase, amp);
      if (a === 'run') return runPose(this.phase, amp);
      if (a === 'wave' || a === 'greet') return greetPose(t);
      if (a === 'listen') return listenPose(t);
      if (a === 'think') return thinkPose(t);
      if (a === 'respond') return respondPose(t);
      return happyPose(t, t - this.since);
    };
    const P = base();
    for (const f of FIELDS) P[f] = 0;
    for (const a of ACTIONS) {
      const w = this.weights[a] / sum;
      if (w < 0.001) continue;
      const pose = get(a);
      for (const f of FIELDS) P[f] += pose[f] * w;
    }

    // blinking, on its own timer
    if (!reduced && this.blinkT < 0 && t > this.nextBlink) this.blinkT = 0;
    let blink = 1;
    if (this.blinkT >= 0) {
      this.blinkT += dt;
      const b = this.blinkT / 0.16;
      blink = 1 - 0.92 * Math.sin(Math.min(1, b) * Math.PI);
      if (b >= 1) { this.blinkT = -1; this.nextBlink = t + 2.2 + Math.random() * 3.8 + (Math.random() < 0.2 ? -1.8 : 0); }
    }

    // apply to the joints
    const j = this.j;
    const set = (name: string, x: number, y: number, z: number) => { const o = j[name]; if (o) o.rotation.set(x, y, z); };
    if (j.root) { j.root.position.x = this.x; j.root.rotation.y = this.yaw; }
    if (j.body) j.body.position.y = P.bodyY;
    if (j.pelvis) j.pelvis.position.x = P.sway;
    set('torso', P.torsoX, P.torsoY, P.torsoZ);
    set('head', P.headX, P.headY, P.headZ);
    set('lSh', P.lShX, 0, P.lShZ); set('rSh', P.rShX, 0, P.rShZ);
    set('lElb', P.lElb, 0, 0); set('rElb', P.rElb, 0, 0);
    set('lWr', 0, 0, P.lWr); set('rWr', 0, 0, P.rWr);
    set('lHip', P.lHip, 0, 0); set('rHip', P.rHip, 0, 0);
    set('lKnee', P.lKnee, 0, 0); set('rKnee', P.rKnee, 0, 0);
    set('lAnk', P.lAnk, 0, 0); set('rAnk', P.rAnk, 0, 0);
    const happy = Math.min(1, Math.max(0, P.happy));
    for (const side of ['l', 'r']) {
      const ring = j[`${side}EyeRing`], arc = j[`${side}EyeArc`], look = j[`${side}EyeLook`];
      if (ring) ring.scale.set(1 - happy * 0.9, (1 - happy) * blink + 0.0001, 1);
      if (arc) arc.scale.set(happy + 0.0001, happy * (0.6 + 0.4 * blink) + 0.0001, 1);
      if (look) look.position.set(P.eyeX * 0.016, P.eyeY * 0.014, 0);
    }
    if (j.mouth) {
      const talk = Math.min(1, Math.max(0, P.mouth));
      const wobble = 0.5 + 0.5 * Math.sin(t * 17) * Math.sin(t * 5.3);
      j.mouth.scale.set(1 + talk * 0.5 * wobble, 1 + talk * 1.8 * wobble, 1);
    }
    if (this.coreMat) this.coreMat.opacity = 0.55 + 0.45 * Math.min(1, P.core) * (0.75 + 0.25 * Math.sin(t * 3));
    if (j.shadow) { const sc = 1 - P.bodyY * 3; j.shadow.scale.set(0.95 * sc, 0.42 * sc, 1); }

    // the clickable area follows the robot (offset from home, in CSS px)
    const px = (this.x - this.bound) * this.zoom;
    if (!(Math.abs(px - this.lastPx) < 0.25)) { this.lastPx = px; this.onMove?.(px); }
  }
}

type Hooks = { onAction?: (a: string) => void; onMove?: (dxPx: number) => void };

function Robot({ open, activity, reduced, hover, onAction, onMove }: { open: boolean; activity: ChatActivity; reduced: boolean; hover: boolean } & Hooks) {
  const A = useAssets();
  const { M, G } = A;
  const rootRef = useRef<THREE.Group>(null);
  const animator = useRef<Animator | null>(null);
  const invalidate = useThree(s => s.invalidate);
  const eyes = useMemo(() => [onHead(-0.33, 0.06), onHead(0.33, 0.06)], []);
  const mouthAt = useMemo(() => onHead(0, -0.24, 1.018), []);

  // with reduced motion nothing animates, but a new state still shows its (still) pose
  useEffect(() => { invalidate(); }, [open, activity, reduced, hover, invalidate]);

  useFrame((state, dt) => {
    if (!rootRef.current) return;
    if (!animator.current) animator.current = new Animator(rootRef.current);
    const a = animator.current;
    a.onAction = onAction; a.onMove = onMove;
    a.fit(state.camera, state.size.width, state.size.height);
    a.step(dt, open, activity, reduced, hover);
  });


  return (
    <group ref={rootRef}>
      <group name="root">
        <mesh name="shadow" geometry={G.plane} material={M.shadow} rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.003, 0.02]} />
        <group name="body">
          <group name="pelvis" position={[0, 0.632, 0]}>
            <mesh geometry={G.sphere} material={M.dark} scale={[0.22, 0.12, 0.18]} />
            <Leg side="l" A={A} />
            <Leg side="r" A={A} />
            <group name="torso" position={[0, 0.07, 0]}>
              <mesh geometry={G.sphere} material={M.shell} scale={[0.3, 0.33, 0.25]} position={[0, 0.27, 0]} />
              {/* chest light */}
              <group position={[0, 0.3, 0.246]}>
                <mesh geometry={G.plane} material={M.glow} scale={0.24} position={[0, 0, 0.004]} />
                <mesh geometry={G.disc} material={M.iris} scale={0.05} position={[0, 0, 0.002]} />
                <mesh geometry={G.ring} material={M.blue} scale={0.85} position={[0, 0, 0.006]} />
                <mesh name="core" geometry={G.disc} material={M.core} scale={0.026} position={[0, 0, 0.009]} />
              </group>
              <mesh geometry={G.collar} material={M.silver} position={[0, 0.57, 0]} rotation={[Math.PI / 2, 0, 0]} />
              <Arm side="l" A={A} />
              <Arm side="r" A={A} />
              <group position={[0, 0.6, 0]}>
                <mesh geometry={G.neck} material={M.silver} position={[0, 0.04, 0]} />
                <group name="head" position={[0, 0.1, 0]}>
                  <group position={[0, 0.3, 0]}>
                    <mesh geometry={G.sphere} material={M.shell} scale={[HEAD_R * HEAD_S.x, HEAD_R * HEAD_S.y, HEAD_R * HEAD_S.z]} />
                    <mesh geometry={G.visor} material={M.screen} scale={[HEAD_R * 1.012 * HEAD_S.x, HEAD_R * 1.012 * HEAD_S.y, HEAD_R * 1.012 * HEAD_S.z]} />
                    <Eye side="l" at={eyes[0]} A={A} />
                    <Eye side="r" at={eyes[1]} A={A} />
                    <group position={mouthAt.pos} quaternion={mouthAt.q}>
                      <mesh name="mouth" geometry={G.mouth} material={M.blue} rotation={[0, 0, Math.PI / 2]} position={[0, 0, 0.004]} />
                    </group>
                    {([-1, 1] as const).map(sd => (
                      <group key={sd} position={[sd * 0.415, 0, 0]} rotation={[0, 0, Math.PI / 2]}>
                        <mesh geometry={G.ear} material={M.dark} />
                        <mesh geometry={G.earRing} material={M.blue} position={[0, sd * -0.037, 0]} rotation={[Math.PI / 2, 0, 0]} />
                      </group>
                    ))}
                    {([-1, 1] as const).map(sd => (
                      <group key={sd} position={[sd * 0.16, 0.3, 0]} rotation={[0, 0, sd * -0.28]}>
                        <mesh geometry={G.antenna} material={M.silver} position={[0, 0.09, 0]} />
                        <mesh geometry={G.small} material={M.blue} scale={0.026} position={[0, 0.2, 0]} />
                      </group>
                    ))}
                  </group>
                </group>
              </group>
            </group>
          </group>
        </group>
      </group>
    </group>
  );
}

/** The canvas: a transparent strip the robot walks in, quiet - it stops drawing when the tab is hidden. An
 *  orthographic camera keeps the robot the same shape anywhere in the strip and maps world units to CSS pixels. */
export default function Robot3D({ open, activity, paused, reduced, hover, fallback, onAction, onMove }: {
  open: boolean; activity: ChatActivity; paused: boolean; reduced: boolean;
  hover: boolean;                    // pointer or focus on the robot: it stops and faces the user
  fallback: React.ReactNode;
  // onAction: the state now playing (idle, walk, run, wave, greet, listen, think, respond, happy);
  // onMove: where the robot is, in px from its home at the right end of the strip (<= 0)
} & Hooks) {
  return (
    <Canvas
      frameloop={paused ? 'never' : reduced ? 'demand' : 'always'}
      dpr={[1, 2]}
      gl={{ alpha: true, antialias: true, powerPreference: 'low-power' }}
      orthographic
      camera={{ position: [0, 2.2, 10], zoom: 34, near: 0.1, far: 40 }}
      onCreated={({ camera }) => camera.lookAt(0, 1.13, 0)}
      fallback={fallback}
      style={{ background: 'transparent', pointerEvents: 'none' }}
      aria-hidden="true"
    >
      <Environment />
      <ambientLight intensity={0.35} />
      <directionalLight position={[2.2, 3.2, 4]} intensity={1.7} />
      <directionalLight position={[-3, 2, -2.5]} intensity={0.8} color="#b5d0ff" />
      <Robot open={open} activity={activity} reduced={reduced} hover={hover} onAction={onAction} onMove={onMove} />
    </Canvas>
  );
}

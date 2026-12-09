"use client";

import { Bloom, EffectComposer } from "@react-three/postprocessing";
import { Canvas, useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";

interface AvatarSceneProps {
  analyser: AnalyserNode | null;
  audioElement: HTMLAudioElement | null;
}

interface Tendril {
  geometry: THREE.TubeGeometry;
  originalPositions: Float32Array;
  phase: number;
}

const coreVertexShader = `
  varying vec2 vUv;
  varying vec3 vPosition;

  void main() {
    vUv = uv;
    vPosition = position;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;

const coreFragmentShader = `
  uniform float time;
  uniform float volume;
  varying vec2 vUv;
  varying vec3 vPosition;

  float hash(vec3 p) {
    p = fract(p * 0.3183099 + vec3(0.1, 0.2, 0.3));
    p *= 17.0;
    return fract(p.x * p.y * p.z * (p.x + p.y + p.z));
  }

  float noise(vec3 p) {
    vec3 i = floor(p);
    vec3 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(
      mix(mix(hash(i), hash(i + vec3(1.0, 0.0, 0.0)), f.x),
          mix(hash(i + vec3(0.0, 1.0, 0.0)), hash(i + vec3(1.0, 1.0, 0.0)), f.x), f.y),
      mix(mix(hash(i + vec3(0.0, 0.0, 1.0)), hash(i + vec3(1.0, 0.0, 1.0)), f.x),
          mix(hash(i + vec3(0.0, 1.0, 1.0)), hash(i + vec3(1.0, 1.0, 1.0)), f.x), f.y),
      f.z
    );
  }

  float fbm(vec3 p) {
    float value = 0.0;
    float amplitude = 0.5;
    for (int octave = 0; octave < 5; octave++) {
      value += amplitude * noise(p);
      p = p * 2.03 + vec3(7.1, 3.7, 5.2);
      amplitude *= 0.5;
    }
    return value;
  }

  void main() {
    vec3 p = normalize(vPosition) * 2.2;
    float angle = time * 0.28 + length(vUv - 0.5) * 3.0;
    mat2 swirl = mat2(cos(angle), -sin(angle), sin(angle), cos(angle));
    p.xy = swirl * p.xy;
    float cloud = fbm(p * 2.4 + vec3(0.0, time * 0.12, -time * 0.08));
    float filament = fbm(p * 5.2 - vec3(time * 0.16, 0.0, time * 0.1));
    float plasma = smoothstep(0.28, 0.78, cloud * 0.68 + filament * 0.55);
    float rim = pow(1.0 - max(dot(normalize(vPosition), vec3(0.0, 0.0, 1.0)), 0.0), 2.0);
    vec3 deepViolet = vec3(0.18, 0.015, 0.52);
    vec3 electricPurple = vec3(1.8, 0.2, 3.2);
    vec3 hotPink = vec3(2.4, 0.28, 1.8);
    vec3 color = mix(deepViolet, electricPurple, plasma);
    color = mix(color, hotPink, smoothstep(0.58, 0.92, filament) * 0.72);
    color += vec3(0.34, 0.08, 0.65) * rim;
    color *= 1.1 + volume * 2.4;
    gl_FragColor = vec4(color, 1.0);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
  }
`;

function createTendrils(): Tendril[] {
  return Array.from({ length: 24 }, (_, index) => {
    const theta = index * 2.399963;
    const z = 1 - (index / 23) * 2;
    const radial = Math.sqrt(1 - z * z);
    const direction = new THREE.Vector3(
      radial * Math.cos(theta),
      radial * Math.sin(theta),
      z,
    );
    const tangent = new THREE.Vector3(-direction.y, direction.x, 0).normalize();
    const length = 1.55 + ((index * 37) % 9) * 0.085;
    const points = [direction.clone().multiplyScalar(0.72)];
    for (let point = 1; point <= 4; point += 1) {
      const progress = point / 4;
      points.push(
        direction
          .clone()
          .multiplyScalar(0.72 + length * progress)
          .addScaledVector(tangent, Math.sin(progress * Math.PI) * (index % 2 ? 0.16 : -0.16)),
      );
    }
    const curve = new THREE.CatmullRomCurve3(points);
    const geometry = new THREE.TubeGeometry(curve, 30, 0.007, 4, false);
    const position = geometry.getAttribute("position");
    return {
      geometry,
      originalPositions: new Float32Array(position.array),
      phase: index * 1.73,
    };
  });
}

function createNebula(): THREE.BufferGeometry {
  const count = 1800;
  const positions = new Float32Array(count * 3);
  for (let index = 0; index < count; index += 1) {
    const y = 1 - (index / (count - 1)) * 2;
    const radius = Math.sqrt(1 - y * y);
    const angle = index * 2.399963;
    const shellRadius = 1.55 + ((index * 17) % 100) / 100 * 1.65;
    positions[index * 3] = Math.cos(angle) * radius * shellRadius;
    positions[index * 3 + 1] = y * shellRadius;
    positions[index * 3 + 2] = Math.sin(angle) * radius * shellRadius;
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));
  return geometry;
}

function AvatarScene({ analyser, audioElement }: AvatarSceneProps): React.JSX.Element {
  const coreRef = useRef<THREE.Mesh>(null);
  const tendrilGroupRef = useRef<THREE.Group>(null);
  const particlesRef = useRef<THREE.Points>(null);
  const volumeRef = useRef(0);
  const frequencyDataRef = useRef<Uint8Array<ArrayBuffer>>(new Uint8Array(new ArrayBuffer(0)));
  const shaderMaterial = useMemo(
    () =>
      new THREE.ShaderMaterial({
        uniforms: {
          time: { value: 0 },
          volume: { value: 0 },
        },
        vertexShader: coreVertexShader,
        fragmentShader: coreFragmentShader,
        toneMapped: false,
      }),
    [],
  );
  const tendrils = useMemo(createTendrils, []);
  const tendrilMaterial = useMemo(
    () =>
      new THREE.MeshBasicMaterial({
        color: new THREE.Color(1.8, 0.25, 3.2),
        transparent: true,
        opacity: 0.84,
        toneMapped: false,
      }),
    [],
  );
  const nebula = useMemo(createNebula, []);
  const particleMaterial = useMemo(
    () =>
      new THREE.PointsMaterial({
        color: new THREE.Color(1.7, 0.5, 2.8),
        size: 0.05,
        transparent: true,
        opacity: 0.8,
        depthWrite: false,
        toneMapped: false,
      }),
    [],
  );

  useFrame(({ clock }) => {
    const time = clock.elapsedTime;
    let targetVolume = 0;
    if (analyser && audioElement && !audioElement.paused) {
      if (frequencyDataRef.current.length !== analyser.frequencyBinCount) {
        frequencyDataRef.current = new Uint8Array(analyser.frequencyBinCount);
      }
      analyser.getByteFrequencyData(frequencyDataRef.current);
      const bassBins = Math.max(1, Math.floor(frequencyDataRef.current.length * 0.18));
      const bassTotal = frequencyDataRef.current
        .subarray(0, bassBins)
        .reduce((total, frequency) => total + frequency, 0);
      targetVolume = bassTotal / (bassBins * 255);
    } else if (analyser && !audioElement) {
      if (frequencyDataRef.current.length !== analyser.frequencyBinCount) {
        frequencyDataRef.current = new Uint8Array(analyser.frequencyBinCount);
      }
      analyser.getByteFrequencyData(frequencyDataRef.current);
      const bassBins = Math.max(1, Math.floor(frequencyDataRef.current.length * 0.18));
      const bassTotal = frequencyDataRef.current
        .subarray(0, bassBins)
        .reduce((total, frequency) => total + frequency, 0);
      targetVolume = bassTotal / (bassBins * 255);
    }
    volumeRef.current = THREE.MathUtils.lerp(volumeRef.current, targetVolume, 0.16);
    const volume = volumeRef.current;

    shaderMaterial.uniforms.time.value = time;
    shaderMaterial.uniforms.volume.value = volume;
    if (coreRef.current) {
      coreRef.current.scale.setScalar(1 + volume * 0.32 + Math.sin(time * 1.7) * 0.018);
      coreRef.current.rotation.y = time * 0.12;
      coreRef.current.rotation.x = Math.sin(time * 0.23) * 0.08;
    }
    if (tendrilGroupRef.current) {
      tendrilGroupRef.current.scale.setScalar(1 + volume * 0.4);
      tendrilGroupRef.current.rotation.y = Math.sin(time * 0.17) * 0.08;
      tendrilMaterial.opacity = 0.62 + volume * 0.38 + Math.sin(time * 4.5) * 0.08;
    }
    for (const tendril of tendrils) {
      const position = tendril.geometry.getAttribute("position");
      for (let vertex = 0; vertex < position.count; vertex += 1) {
        const offset = vertex * 3;
        const wave = Math.sin(time * 12 + tendril.phase + vertex * 0.38) * (0.008 + volume * 0.025);
        position.setXYZ(
          vertex,
          tendril.originalPositions[offset] + wave,
          tendril.originalPositions[offset + 1] + Math.cos(time * 10 + tendril.phase + vertex * 0.31) * (0.008 + volume * 0.025),
          tendril.originalPositions[offset + 2] + Math.sin(time * 14 + tendril.phase + vertex * 0.22) * (0.008 + volume * 0.025),
        );
      }
      position.needsUpdate = true;
      tendril.geometry.computeVertexNormals();
    }
    if (particlesRef.current) {
      particlesRef.current.rotation.y = time * 0.055;
      particlesRef.current.rotation.x = Math.sin(time * 0.11) * 0.09;
    }
  });

  return (
    <>
      <group>
        <mesh ref={coreRef} material={shaderMaterial}>
          <sphereGeometry args={[0.72, 64, 64]} />
        </mesh>
        <group ref={tendrilGroupRef}>
          {tendrils.map((tendril, index) => (
            <mesh key={index} geometry={tendril.geometry} material={tendrilMaterial} />
          ))}
        </group>
        <points ref={particlesRef} geometry={nebula} material={particleMaterial} />
      </group>
      <EffectComposer autoClear={false} enableNormalPass={false}>
        <Bloom luminanceThreshold={0.2} intensity={1.5} mipmapBlur />
      </EffectComposer>
    </>
  );
}

export default function BhairavAvatarCanvas({
  analyser,
  audioElement,
}: AvatarSceneProps): React.JSX.Element {
  return (
    <Canvas
      camera={{ position: [0, 0, 8], fov: 42 }}
      dpr={[1, 1.5]}
      gl={{
        alpha: true,
        antialias: true,
        preserveDrawingBuffer: true,
        toneMapping: THREE.NoToneMapping,
      }}
      style={{ background: "transparent" }}
      onCreated={({ gl }) => gl.setClearColor(0x000000, 0)}
      aria-hidden="true"
    >
      <AvatarScene analyser={analyser} audioElement={audioElement} />
    </Canvas>
  );
}

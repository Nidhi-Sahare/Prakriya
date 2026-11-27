import { useEffect, useRef, useState } from 'react';
import {
  AmbientLight, Color, DirectionalLight, GridHelper, Group, Mesh, MeshStandardMaterial, OrthographicCamera,
  Scene, WebGLRenderer,
} from 'three';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { MEDIA } from './demos';

const COMPONENTS = [
  { size: [2.28, .17, 1.69], at: [0, 1.8, 0], spread: [0, .57, 0], color: '#c98643' },
  { size: [.17, 1.7, 1.48], at: [-.81, .88, 0], spread: [-.66, -.19, 0], color: '#bc7839' },
  { size: [.17, 1.7, 1.48], at: [.81, .88, 0], spread: [.66, -.19, 0], color: '#ad6733' },
  { size: [1.58, .24, .18], at: [0, .61, 0], spread: [0, -.11, .67], color: '#da9c58' },
];

export default function FurnitureModel() {
  const surface = useRef(null);
  const controls = useRef(null);
  const [assembled, setAssembled] = useState(0);
  const [angle, setAngle] = useState(35);
  const [unavailable, setUnavailable] = useState(false);

  useEffect(() => {
    const canvas = surface.current;
    let renderer;
    try { renderer = new WebGLRenderer({ canvas, antialias: true, alpha: false }); }
    catch { setUnavailable(true); return; }
    const scene = new Scene();
    scene.background = new Color('#e9e3d5');
    const camera = new OrthographicCamera(-2.7, 2.7, 1.65, -1.65, .1, 100);
    const furniture = new Group();
    scene.add(furniture);
    const parts = COMPONENTS.map(item => {
      const geometry = new RoundedBoxGeometry(...item.size, 3, .055);
      const material = new MeshStandardMaterial({ color: item.color, roughness: .65 });
      const mesh = new Mesh(geometry, material);
      furniture.add(mesh);
      return mesh;
    });
    const grid = new GridHelper(12, 24, '#9a9b83', '#cbc8b5');
    grid.position.y = -.16; scene.add(grid);
    const key = new DirectionalLight('#fff3d9', 3);
    key.position.set(-4, 8, 5);
    const fill = new DirectionalLight('#fbefdf', 1);
    fill.position.set(5, 0, -4);
    scene.add(key, fill, new AmbientLight('#e2f0db', .65));

    let value = 0, rotation = 35;
    function draw() {
      const { width, height } = canvas.getBoundingClientRect();
      if (!height || !width) return;
      const radius = width / height;
      const halfHeight = Math.max(1.6, 2.25 / radius);
      camera.top = halfHeight; camera.bottom = -halfHeight;
      camera.left = -halfHeight * radius; camera.right = halfHeight * radius;
      camera.updateProjectionMatrix();
      const radians = rotation * Math.PI / 180;
      camera.position.set(5 * Math.sin(radians), 3.3, 5 * Math.cos(radians));
      camera.lookAt(0, 1.12, 0);
      parts.forEach((part, i) => {
        const data = COMPONENTS[i];
        part.position.set(...data.at.map((coordinate, j) => coordinate + data.spread[j] * (1 - value / 100)));
      });
      renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
      renderer.setSize(width, height, false);
      renderer.render(scene, camera);
    }
    controls.current = (progress, turn) => { value = progress; rotation = turn; draw(); };
    const observer = new ResizeObserver(draw);
    observer.observe(canvas);
    draw();
    return () => {
      observer.disconnect();
      parts.forEach(part => { part.geometry.dispose(); part.material.dispose(); });
      grid.geometry.dispose(); grid.material.dispose(); renderer.dispose(); controls.current = null;
    };
  }, []);

  useEffect(() => { controls.current?.(assembled, angle); }, [assembled, angle]);

  if (unavailable) return <figure className="story-image"><img src={MEDIA + 'exploded-stool.webp'} alt="Exploded stool illustration. Interactive model unavailable."/></figure>;
  return <div className="model-sheet">
    <canvas ref={surface} aria-label="Interactive 3D plywood bench assembly"/>
    <div className="model-controls">
      <label>Assemble the model <input type="range" min="0" max="100" value={assembled} onChange={e => setAssembled(Number(e.target.value))}/></label>
      <label>Rotate view <input type="range" min="-180" max="180" value={angle} onChange={e => setAngle(Number(e.target.value))}/></label>
    </div>
  </div>;
}

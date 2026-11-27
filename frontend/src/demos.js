import sideTable from '../../examples/side_table_plan.json' with { type: 'json' };
import { api, sessionPath } from './api.js';

export const MEDIA = '/media/';
export const recordingPreviews = [
  { id: 'side-table', title: 'LACK Side Table', still: 'lack-side-table-dev3.webp', alt: 'A person fitting a leg to a white LACK side table' },
  { id: 'coffee-table', title: 'LACK Coffee Table', still: 'lack-coffee-table-dev3.webp', alt: 'A person fastening a leg to a LACK coffee table' },
  { id: 'drawer', title: 'KALLAX Drawer', still: 'kallax-drawer-dev3.webp', alt: 'A person fitting panels to a KALLAX drawer' },
];

const action = verb => ({ verb });
const component = (id, name, quantity) => ({ id, name, quantity });
const build = (plan_id, product, parts, hardware, tools, steps) => ({
  plan_id, product, review_status: 'approved', extractor: { origin: 'hand-written demonstration' },
  parts, hardware, tools, steps: steps.map((step, i) => ({
    ...step, step_id: i + 1, prerequisites: i > 0 ? [i] : [],
  })),
});

export const demos = [
  {
    id: 'side-table', title: 'The Side Table', category: 'Quick build', artwork: 'mint', position: 'left',
    description: 'Align the legs and work through a repeated fastening step.',
    plan: { ...sideTable, product: 'The Side Table' },
  },
  {
    id: 'shoe-rack', title: 'The Shoe Rack', category: 'Multi-part build', artwork: 'rose', position: 'center',
    description: 'Fit shelf slats into the frame, then secure each side.',
    plan: build('demo-shoe-rack', 'The Shoe Rack',
      [component('A', 'End frame', 2), component('B', 'Shelf slat set', 2)],
      [component('H', 'Fastener set', 1)], [{ name: 'Hex key' }], [
        { instruction: 'Lay the first end frame on its side and align the shelf ends with the slots.', parts: ['A', 'B'], expected_actions: [action('lay down'), action('align')] },
        { instruction: 'Insert the lower and upper shelf ends into the frame.', parts: ['A', 'B'], expected_actions: [action('insert')], repeat_count: 2 },
        { instruction: 'Fit the opposite frame over the shelf ends and secure the fasteners with the hex key.', parts: ['A', 'B'], hardware: ['H'], tools: ['Hex key'], expected_actions: [action('attach'), action('tighten')] },
      ]),
  },
  {
    id: 'bookshelf', title: 'The Bookshelf', category: 'Sequence build', artwork: 'gold', position: 'right',
    description: 'Build the case in order, square the frame, and position a shelf.',
    plan: build('demo-bookshelf', 'The Bookshelf',
      [component('S', 'Side panel', 2), component('R', 'Rail', 2), component('B', 'Back panel', 1), component('C', 'Shelf', 1)],
      [component('D', 'Dowel set', 1)], [], [
        { instruction: 'Position the side panels with their slots facing one another.', parts: ['S'], orientation: 'Slots face inwards.', expected_actions: [action('position')] },
        { instruction: 'Insert the dowels, then attach the top and bottom rails.', parts: ['R', 'S'], hardware: ['D'], expected_actions: [action('insert'), action('attach')] },
        { instruction: 'Align the frame and slide the back panel into the grooves.', parts: ['B', 'S'], expected_actions: [action('align'), action('slide')] },
        { instruction: 'Slide the shelf into its supports.', parts: ['C'], expected_actions: [action('slide')] },
      ]),
  },
];

export function sampleObservations(step, lastTime) {
  let t = (lastTime ?? 0) + 0.25;
  const observations = [];
  for (const action of step.expected_actions.filter(item => !item.optional)) {
    for (let occurrence = 0; occurrence < action.required - action.observed; occurrence += 1) {
      observations.push({ t, verb: 'none', confidence: 1 });
      for (let frame = 0; frame < 3; frame += 1) {
        t += 0.2;
        observations.push({ t, verb: action.verb, confidence: 0.96 });
      }
      t += 0.2;
    }
  }
  return observations;
}

export async function startSample(sample) {
  const key = 'prakriya.demo.' + sample.id;
  const saved = sessionStorage.getItem(key);
  let current;
  if (saved) {
    try { current = await api(sessionPath(saved)); }
    catch (error) { if (error.status !== 404) throw error; }
  }
  if (!current) {
    const result = await api('/api/assembly/sessions', { method: 'POST', data: { plan: sample.plan } });
    current = result.state;
    sessionStorage.setItem(key, current.session_id);
  }
  if (current.status === 'idle') await api(sessionPath(current.session_id) + '/start', { method: 'POST' });
  return '/assembly/' + current.session_id + '?demo=' + sample.id;
}

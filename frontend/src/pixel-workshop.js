const ink = '#292820', cream = '#fff2d8', gold = '#C9A56B';
const rust = '#9b643b', darkWood = '#754928', wood = '#b77a46', paleWood = '#edcc88';
const sage = '#556143';
const floor = 181;
const slots = [54, 111, 174, 232, 290];
const table = 386;
const legs = [-36, 29, -20, 43];
const introEnd = 3.2, partTime = 2.95, doneAt = introEnd + partTime * 5;
export const LOOP = 23;
const clamp = t => Math.max(0, Math.min(1, t));
const ease = t => { const x = clamp(t); return x * x * (3 - 2 * x); };
const mix = (a, b, f) => a + (b - a) * f;

const messages = {
  manual: ['Manual looks complicated.', 'Let’s sort the pieces first.'],
  scan: ['Five components identified.', 'One tabletop and four legs.'],
  wrong: ['Wrong piece!', 'The short offcut does not match.'],
  complete: ['Build complete!', 'Look what you made.'],
};

export function workshopFrame(seconds) {
  const t = seconds % LOOP;
  if (t < introEnd) {
    return { t, index: -1, attached: 0, progress: 0, x: 31, carry: false, walk: false,
      direction: 1, phase: t < 1.45 ? 'manual' : 'scan' };
  }
  if (t >= doneAt) {
    return { t, index: -1, attached: 5, progress: ease((t - doneAt) / .65), x: table - 63, carry: false,
      walk: false, direction: 1, phase: 'complete' };
  }
  const index = Math.min(4, Math.floor((t - introEnd) / partTime));
  const p = (t - introEnd - index * partTime) / partTime;
  const pickup = slots[index] - (index === 0 ? 31 : 24);
  const destination = table - 62;
  const rejection = index === 1 && p >= .24 && p < .41;
  const carryStart = index === 1 ? .41 : .24;
  const x = p < .24 ? mix(index ? destination : 31, pickup, ease(p / .20))
    : mix(pickup, destination, ease((p - carryStart) / (.64 - carryStart)));
  const phase = rejection ? 'wrong' : p < carryStart ? 'find' : p < .64 ? 'carry' : p < .81 ? 'fit'
    : index ? 'fasten' : 'placed';
  return { t, index, phase, progress: p, x, direction: p < .24 && index ? -1 : 1,
    walk: p < .2 || (p >= carryStart && p < .64), carry: p >= carryStart && p < .81,
    attached: index + Number(p >= .81) };
}

export function workshopMessage(frame) {
  const { phase, index } = frame;
  const part = index === 0 ? 'tabletop' : 'leg ' + index;
  return messages[phase] ?? ({
    find: ['Find the ' + part + '.', 'Match it to the manual.'],
    carry: ['Component matched.', 'Carry the ' + part + ' to the table.'],
    fit: ['Line it up.', 'Set it against the marked joint.'],
    fasten: ['Fasten leg ' + index + '.', 'Secure the connection.'],
    placed: ['Tabletop in place.', 'The legs are next.'],
  })[phase];
}

const mascot = [
  '....XXXXXX....', '...XHHHHHHX...', '..XHHGHHHHHX..', '..XHHGHHHHHX..',
  '.XXXXXXXXXXXX.', '..XSSSSSSSX...', '..XSSSSXSSX...', '..XSSSSXSSSX..',
  '..XSSSSSSSX...', '...XSSSSSX....', '....XXXXX.....', '..XWWBWBWWX...',
  '.XWWWBYBWWWX..', '.XWWBBBBBWWX..', '..XBBGBBBBX...', '..XBBGGBBBX...',
  '..XBBBBBBBX...', '...XXXXXXX....',
];
const colors = { X: ink, H: '#f0c252', G: gold, S: '#bc8056', W: cream, B: rust, Y: '#f1cc77' };
const star = ['.....XX.....', '....XXXX....', '....XXXX....', 'XXXXXXXXXXXX', '.XXXXXXXXXX.',
  '..XXXXXXXX..', '...XXXXXX...', '..XXXXXXXX..', '..XXX..XXX..', '.XX......XX.'];

export function paintWorkshop(ctx, f, hop = 0) {
  const rect = (x, y, w, h, color) => {
    ctx.fillStyle = color;
    ctx.fillRect(Math.round(x), Math.round(y), Math.round(w), Math.round(h));
  };
  const text = (value, x, y, size = 8, color = ink) => {
    ctx.fillStyle = color;
    ctx.font = 'bold ' + size + 'px monospace';
    ctx.fillText(value, Math.round(x), Math.round(y));
  };
  const scan = (x, y, w, h, color) => {
    for (const left of [x, x + w - 2]) {
      rect(left, y, 2, 5, color);
      rect(left, y + h - 5, 2, 5, color);
    }
    for (const top of [y, y + h - 2]) {
      rect(x, top, 6, 2, color);
      rect(x + w - 6, top, 6, 2, color);
    }
  };
  const piece = (x, y, kind, flat = false) => {
    const [w, h] = kind === 0 ? [78, 9] : flat ? [30, 8] : [9, 34];
    const left = x - w / 2, top = y - h / 2;
    rect(left, top, w, h, ink);
    rect(left + 1, top + 1, w - 2, h - 2, wood);
    rect(left + 2, top + 2, flat || kind === 0 ? w - 4 : 3, flat || kind === 0 ? 3 : h - 4, paleWood);
    if (kind === 0) rect(left + 12, top + 2, 24, 1, cream);
  };

  const view = Math.round(clamp((f.x - 85) / 155) * 156);
  rect(0, 0, 320, 240, '#d6b47a');
  rect(0, 36, 320, 6, '#c59f64');
  for (let i = 0; i < 5; i += 1) {
    const x = i * 109 - view * .23 + 15;
    rect(x, 48, 76, 98, '#ae834c');
    rect(x + 3, 51, 70, 92, '#eace92');
    rect(x + 5, 54, 65, 71, '#efdaa2');
    rect(x + 36, 52, 3, 90, '#ba945d');
    rect(x + 3, 87, 70, 3, '#ba945d');
    for (let j = 0; j < 4; j += 1) rect(x + 10 + j * 7, 58 + j * 4, 4, 18, '#f5e0aa');
  }
  for (let i = 0; i < 5; i += 1) {
    const x = i * 116 - view * .44 - 8;
    rect(x, 119, 100, 60, '#b78e56');
    rect(x + 3, 139, 94, 3, '#9a6c40');
    rect(x + 3, 167, 94, 4, '#9a6c40');
    rect(x + 18, 128, 19, 11, '#a77645');
    rect(x + 47, 151, 25, 16, '#ad8150');
  }
  rect(0, floor, 320, 39, '#a57b46');
  rect(0, floor, 320, 2, ink);
  rect(0, 208, 320, 1, '#875c35');
  for (let i = 0; i < 6; i += 1) rect((i * 67 + view) % 320, 194, 14, 1, '#c0985e');

  ctx.save();
  ctx.translate(-view, 0);
  for (let i = f.attached; i < slots.length; i += 1) {
    if (f.carry && i === f.index) continue;
    piece(slots[i], i ? floor - 17 : floor - 5, i);
    if (f.index === i && f.phase === 'find') scan(slots[i] - (i ? 10 : 43), i ? 141 : 168, i ? 20 : 86, i ? 43 : 16, cream);
  }
  if (f.phase === 'wrong') {
    rect(slots[1] + 15, floor - 8, 24, 7, darkWood);
    scan(slots[1] + 12, floor - 13, 30, 16, '#883e2c');
    text('X', slots[1] + 24, floor - 17, 11, '#883e2c');
  }

  const top = mix(floor - 7, floor - 35, f.phase === 'complete' ? f.progress : 0);
  const legOffset = f.phase === 'complete' ? mix(-17, 17, f.progress) : -17;
  if (f.attached > 0) {
    for (let i = f.attached - 2; i >= 0; i -= 1) piece(table + legs[i], top + legOffset, 1);
    piece(table, top, 0);
  }
  if (f.carry) {
    const fit = ease((f.progress - .64) / .17);
    piece(mix(f.x + 28, f.index ? table + legs[f.index - 1] : table, fit),
      mix(floor - 19, f.index ? floor - 24 : floor - 7, fit), f.index, fit < .62);
  }
  if (f.index > 0 && (f.phase === 'fit' || f.phase === 'fasten')) {
    const joint = table + legs[f.index - 1];
    scan(joint - 8, floor - 17, 16, 18, cream);
    if (f.phase === 'fasten') {
      for (let i = 0; i < 5; i += 1) {
        const distance = (f.progress - .8) * (30 + i * 5);
        rect(joint + Math.cos(i * 6 / 5) * distance, floor - 13 + Math.sin(i * 6 / 5) * distance, 2, 2, '#ffe596');
      }
    }
  }
  if (f.phase === 'manual' || f.phase === 'scan') {
    rect(f.x + 17, floor - 30, 29, 21, ink);
    rect(f.x + 18, floor - 29, 27, 19, cream);
    rect(f.x + 30, floor - 29, 1, 19, rust);
    for (let i = 0; i < 4; i += 1) {
      rect(f.x + 20, floor - 26 + i * 4, 7, 1, rust);
      rect(f.x + 34, floor - 26 + i * 4, 8, 1, rust);
    }
    if (f.phase === 'scan') scan(f.x + 13, floor - 34, 36, 30, cream);
  }

  const celebration = f.phase === 'complete' && f.progress === 1;
  const jump = 15 * Math.sin(Math.PI * hop) + (celebration ? 9 * Math.abs(Math.sin((f.t - doneAt) * 9)) : 0);
  ctx.save();
  ctx.translate(Math.round(f.x), Math.round(floor - jump));
  ctx.scale(f.direction, 1);
  const stride = f.walk ? Math.round(Math.sin(f.t * 22) * 5) : 0;
  rect(-11 + stride, -8, 10, 9, ink); rect(2 - stride, -8, 10, 9, ink);
  mascot.forEach((row, y) => [...row].forEach((pixel, x) => {
    if (colors[pixel]) rect(x * 2 - 14, y * 2 - 47, 2, 2, colors[pixel]);
  }));
  if (f.carry || f.phase === 'fasten' || celebration) {
    rect(10, celebration ? -38 : -23, 13, 5, colors.S);
    if (f.phase === 'fasten') {
      rect(20, -29, 14, 7, ink); rect(21, -28, 9, 4, gold); rect(24, -22, 4, 6, ink);
      rect(34, -27, 5, 2, cream);
    }
  }
  ctx.restore();

  if (f.phase === 'complete') {
    const glow = ease((f.t - doneAt) / .7);
    star.forEach((row, y) => [...row].forEach((pixel, x) => {
      if (pixel === 'X') rect(table + (x - 6) * 2, 92 + y * 2 - glow * 12, 2, 2, '#ffe198');
    }));
    for (let i = 0; i < 12; i += 1) {
      const spread = 14 + glow * 21;
      rect(table + Math.sin(i * 2.1) * spread, 96 + Math.cos(i * 2.1) * spread, 2, 2, i % 2 ? cream : sage);
    }
    text('+100 XP', table - 19, 121, 9);
  }
  ctx.restore();

  const [title, subtitle] = workshopMessage(f);
  const w = Math.max(title.length * 5.6, subtitle.length * 4.3) + 16;
  const x = Math.max(5, Math.min(315 - w, f.x - view + 10));
  rect(x, 6, w, 32, ink);
  rect(x + 2, 8, w - 4, 28, cream);
  rect(x + 14, 36, 6, 4, ink);
  text(title, x + 7, 19, 9, f.phase === 'wrong' ? '#883e2c' : ink);
  text(subtitle, x + 7, 30, 7, darkWood);
  rect(0, 220, 320, 20, ink);
  for (let i = 0; i < 5; i += 1) rect(8 + i * 12, 227, 8, 6, i < f.attached ? gold : '#67523a');
  text(f.attached + '/5 PARTS', 76, 233, 8, cream);
  text(f.phase === 'complete' ? 'QUEST COMPLETE' : 'ASSEMBLY IN PROGRESS', 210, 233, 7, cream);

  const shutter = ease(1 - Math.min(f.t, LOOP - f.t) / .35);
  const edge = Math.round(shutter * 20) * 8;
  if (edge) {
    rect(0, 0, edge, 240, ink);
    rect(320 - edge, 0, edge, 240, ink);
  }
}

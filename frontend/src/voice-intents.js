/** Deterministic spoken and typed help grounded in the current approved step. */
export function voiceIntent(phrase) {
  const words = phrase.toLowerCase().replace(/[^a-z\d\s]/g, ' ').replace(/\s+/g, ' ').trim();
  if (/^(please )?(pause( assembly)?|take a break)( please)?$/.test(words)) return 'pause';
  if (/^(please )?(resume( assembly)?|continue assembly)( please)?$/.test(words)) return 'resume';
  if (/^(please )?(go back|previous step)( please)?$/.test(words)) return 'back';
  if (/^(please )?confirm (this |the )?step( please)?$/.test(words)) return 'confirm';
  if (/^(please )?(next step|go to the next step)( please)?$/.test(words)) return 'next';
  if (/correct|doing .* right|is this right|right way|is this okay/.test(words)) return 'correctness';
  if (/\b(screws?|bolts?|fasteners?|hardware|dowels?)\b/.test(words)) return 'hardware';
  if (/tool|wrench|key|screwdriver/.test(words)) return 'tools';
  if (/simpl|explain|break .* down/.test(words)) return 'simpler';
  if (/safety|warn|caution/.test(words)) return 'warnings';
  if (/diagram|manual|page|picture/.test(words)) return 'source';
  if (/repeat|read|what (do|should) i do|what s next|what is next/.test(words)) return 'instruction';
  if (/help|stuck/.test(words)) return 'help';
  return 'unknown';
}

export function answerStep(intent, step, plan, state) {
  if (intent === 'correctness') return 'I can read the plan and its warnings. This session cannot verify your physical work. Check the diagram or instruction before confirming.';
  if (!step) return state.status === 'completed' ? 'This session is complete. You can review its history.' : 'Start assembly to open the first instruction.';
  const sayParts = items => items.map(item => [item.name, item.id && 'ID ' + item.id].filter(Boolean).join(', ')).join('; ');
  if (intent === 'hardware') {
    const items = plan.hardware.filter(item => step.hardware.includes(item.id));
    return items.length ? 'Hardware listed for this step: ' + sayParts(items) + '.' : 'The plan does not specify hardware for this step.';
  }
  if (intent === 'tools') return step.tools.length ? 'Tools listed for this step: ' + step.tools.join(', ') + '.' : 'The plan does not specify a tool for this step.';
  if (intent === 'warnings') return step.warnings.length || plan.warnings.length
    ? [...plan.warnings, ...step.warnings].join(' ') : 'The saved plan lists no warning for this step. Refer to the original manual for safety instructions.';
  if (intent === 'source') {
    const pages = [...new Set([...step.source_pages, ...step.source_refs.map(ref => ref.page)])];
    return pages.length ? 'The plan refers to manual ' + (pages.length > 1 ? 'pages ' : 'page ') + pages.join(', ') + '.' : 'This step has no saved page reference.';
  }
  if (intent === 'next') return state.confirmation.required ? 'First check the current step. When the work matches the plan, say confirm step or use Confirm completion.' : 'Finish the current instruction before advancing: ' + step.instruction;
  if (intent === 'simpler' || intent === 'help') {
    const parts = plan.parts.filter(item => step.parts.includes(item.id));
    return [parts.length ? 'Set out: ' + sayParts(parts) + '.' : '', step.instruction, step.orientation,
      step.warnings.length ? 'Check the warning: ' + step.warnings.join(' ') : ''].filter(Boolean).join(' ');
  }
  if (intent === 'instruction') return [step.instruction, step.orientation, ...step.warnings].filter(Boolean).join(' ');
  return 'I can read or repeat the current step, list hardware or tools, or find its source pages. Try “Which screw do I need?”';
}

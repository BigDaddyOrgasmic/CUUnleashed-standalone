import { experimental, setExperimental } from '../runtime/features.mjs';

/**
 * The Device-page switch. Kept out of #device-settings, which needs a
 * connection, so the gate can be flipped before any device is paired.
 * @param {{storage?: object, toggle?: any, hint?: any, card?: any}} [options]
 */
export function featureGateView(options = {}) {
  const toggle = options.toggle ?? document.getElementById('feature-gate-toggle');
  const hint = options.hint ?? document.getElementById('feature-gate-hint');
  const card = options.card ?? document.getElementById('feature-gate');

  const remembered = globalThis.document?.getElementById('remembered-keys-card') ?? null;

  function paint(on) {
    toggle.setAttribute('aria-checked', String(on));
    hint.textContent = on
      ? 'On. Experimental functions are shown.'
      : 'Off. Stock Unleashed only; turn on to show experimental functions.';
    card.hidden = false;
    if (remembered) {
      remembered.hidden = !on;
    }
  }

  toggle.onclick = () => {
    paint(setExperimental(!experimental(options.storage), options.storage));
  };

  paint(experimental(options.storage));
  return { refresh: () => paint(experimental(options.storage)) };
}

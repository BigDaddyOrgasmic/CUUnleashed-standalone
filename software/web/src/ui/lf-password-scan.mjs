import { experimental, onFeaturesChange, setExperimental } from '../runtime/features.mjs';
import { passwordScan, setPasswordScan } from '../runtime/lf-password.mjs';
import { setPasswordAware } from '../device/lf-program.mjs';

/**
 * Row inside the experimental card. Scans of a locked tag only try the factory
 * passwords while this is on; the program dialog's switch stays a write option.
 * @param {{storage?: object, row?: any, toggle?: any}} [options]
 */
export function lfPasswordScanView(options = {}) {
  const row = options.row ?? document.getElementById('lf-password-scan-row');
  const toggle = options.toggle ?? document.getElementById('lf-password-scan');

  function paint() {
    const gate = experimental(options.storage);
    const on = gate && passwordScan(options.storage);
    row.hidden = !gate;
    toggle.disabled = !gate;
    toggle.checked = on;
    setPasswordAware(on);
  }

  toggle.onchange = () => {
    toggle.checked = setPasswordScan(toggle.checked, options.storage);
    setPasswordAware(toggle.checked);
  };

  /* Deep link target: open the gate if needed, then show and focus the row. */
  function reveal() {
    if (!experimental(options.storage)) {
      setExperimental(true, options.storage);
    }
    paint();
    row.scrollIntoView({ block: 'center' });
    toggle.focus({ preventScroll: true });
  }

  onFeaturesChange(paint);
  paint();
  return { refresh: paint, reveal };
}

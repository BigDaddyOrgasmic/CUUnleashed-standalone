import { Device } from '../device/device.mjs';
import { withDevice } from '../device/transport.mjs';
import { prepareLfCopy, programLfCopy, setPasswordAware } from '../device/lf-program.mjs';
import { renderLfChip } from './lf-chip.mjs';
import { lfIdentity } from '../documents/lf.mjs';
import { encodeSlotImage, typeName } from '../documents/slot-image.mjs';

export async function copyLfToTag(source, signal, onProgress) {
  if (signal.aborted) {
    return;
  }
  // Freeze the document before the user places a different tag on the antenna.
  const frozen = structuredClone(source);
  encodeSlotImage(frozen);
  const controller = new AbortController();
  const dialog = document.createElement('dialog');
  dialog.className = 'app-dialog';
  dialog.setAttribute('aria-labelledby', 'lf-program-title');
  const form = document.createElement('form');
  const heading = document.createElement('h2');
  heading.id = 'lf-program-title';
  const message = document.createElement('p');
  message.setAttribute('role', 'status');
  message.setAttribute('aria-live', 'polite');
  const chip = document.createElement('div');
  chip.className = 'lf-chip';
  chip.hidden = true;
  const summary = document.createElement('dl');
  summary.className = 'lf-plan';
  for (const [label, text] of [
    ['Format', typeName(frozen.type)],
    ['New ID', lfIdentity(frozen).replace(/^ID /, '')]
  ]) {
    const term = document.createElement('dt');
    term.textContent = label;
    const value = document.createElement('dd');
    value.textContent = text;
    summary.append(term, value);
  }
  const detail = document.createElement('p');
  detail.className = 'memory-hint';

  /* Password opt-in: off means the write blanks block 7. */
  const settings = document.createElement('fieldset');
  settings.className = 'lf-password-settings';
  const setLabel = document.createElement('label');
  setLabel.className = 'lf-password-switch';
  const setSwitch = document.createElement('input');
  setSwitch.type = 'checkbox';
  setSwitch.id = 'lf-password-set';
  setLabel.append(setSwitch, document.createTextNode(' Set a password on the tag'));
  const newLabel = document.createElement('label');
  newLabel.className = 'field';
  newLabel.htmlFor = 'lf-password';
  newLabel.textContent = 'New password (required)';
  const password = document.createElement('input');
  password.id = 'lf-password';
  password.className = 'dialog-input';
  password.inputMode = 'text';
  password.pattern = '[0-9a-fA-F]{8}';
  password.autocomplete = 'off';
  password.hidden = true;
  newLabel.hidden = true;
  const passwordHint = document.createElement('p');
  passwordHint.className = 'memory-hint';
  passwordHint.textContent =
    '4 bytes, 8 hex characters. Leave the switch off to remove an existing password: block 7 is written blank.';
  passwordHint.hidden = true;
  const oldLabel = document.createElement('label');
  oldLabel.className = 'field';
  oldLabel.htmlFor = 'lf-old-password';
  oldLabel.textContent = 'Current password (optional, only if the tag has one)';
  const oldPassword = document.createElement('input');
  oldPassword.id = 'lf-old-password';
  oldPassword.className = 'dialog-input';
  oldPassword.inputMode = 'text';
  oldPassword.pattern = '[0-9a-fA-F]{8}';
  oldPassword.autocomplete = 'off';
  oldPassword.hidden = true;
  oldLabel.hidden = true;
  const passwordError = document.createElement('p');
  passwordError.id = 'lf-password-error';
  passwordError.className = 'memory-hint';
  passwordError.setAttribute('role', 'alert');
  settings.append(setLabel, newLabel, password, passwordHint, oldLabel, oldPassword, passwordError);

  // An empty current password is allowed: the firmware tries its factory keys.
  function passwordProblem() {
    if (!setSwitch.checked) {
      return { field: null, message: '' };
    }
    if (!/^[0-9a-f]{8}$/i.test(password.value.replace(/\s/g, ''))) {
      return { field: password, message: 'Enter the 4-byte password as 8 hexadecimal characters.' };
    }
    if (oldPassword.value.trim() && !/^[0-9a-f]{8}$/i.test(oldPassword.value.replace(/\s/g, ''))) {
      return {
        field: oldPassword,
        message: 'Enter the 4-byte current password as 8 hexadecimal characters, or leave it empty.'
      };
    }
    return { field: null, message: '' };
  }

  setSwitch.onchange = () => {
    password.hidden = !setSwitch.checked;
    newLabel.hidden = !setSwitch.checked;
    passwordHint.hidden = !setSwitch.checked;
    oldPassword.hidden = !setSwitch.checked;
    oldLabel.hidden = !setSwitch.checked;
    /* A scan of a locked tag only tries the keys while the switch is on. */
    setPasswordAware(setSwitch.checked);
    const problem = passwordProblem();
    passwordError.textContent = problem.message;
    confirm.disabled = problem.field !== null;
    if (setSwitch.checked) {
      password.focus();
    }
  };
  // Live feedback: the confirm button stays disabled until the values parse.
  for (const field of [password, oldPassword]) {
    field.oninput = () => {
      // Keep only hex digits so a stray space or letter cannot pass by eye.
      const clean = field.value.replace(/[^0-9a-f]/gi, '').slice(0, 8);
      if (clean !== field.value) {
        field.value = clean;
      }
      passwordError.textContent = passwordProblem().message;
      confirm.disabled = setSwitch.checked && passwordProblem().field !== null;
    };
  }

  const actions = document.createElement('div');
  actions.className = 'dialog-actions lf-program-actions';
  const cancel = document.createElement('button');
  cancel.type = 'button';
  cancel.className = 'secondary';
  const confirm = document.createElement('button');
  confirm.type = 'submit';
  confirm.className = 'primary-action';
  actions.append(cancel, confirm);
  form.append(heading, message, chip, summary, settings, detail, actions);
  dialog.append(form);
  let resolveChoice;

  function stop() {
    controller.abort();
    resolveChoice?.(false);
    dialog.close();
  }

  function choose(title, text, label) {
    if (controller.signal.aborted) {
      return Promise.resolve(false);
    }
    heading.textContent = title;
    message.textContent = text;
    message.hidden = !text;
    cancel.textContent = 'Cancel';
    confirm.textContent = label;
    confirm.disabled = false;
    return new Promise((resolve) => {
      resolveChoice = resolve;
      cancel.focus();
    });
  }

  function progress(text) {
    resolveChoice = null;
    confirm.disabled = true;
    cancel.textContent = 'Stop';
    message.textContent = text;
    message.hidden = false;
    onProgress(text);
  }

  cancel.onclick = stop;
  dialog.oncancel = (event) => {
    event.preventDefault();
    stop();
  };
  form.onsubmit = (event) => {
    event.preventDefault();
    if (confirm.disabled) {
      return;
    }
    const problem = passwordProblem();
    passwordError.textContent = problem.message;
    if (problem.field) {
      problem.field.focus();
      return;
    }
    {
      resolveChoice?.(true);
      resolveChoice = null;
      confirm.disabled = true;
    }
  };
  signal.addEventListener('abort', stop, { once: true });
  document.body.append(dialog);
  dialog.showModal();

  try {
    detail.textContent = 'A T55x7 target is required. A protected tag is opened with its password.';
    if (!(await choose('Program a tag', 'Place the target tag on the LF antenna.', 'Check target'))) {
      return;
    }
    const device = new Device(controller.signal);
    return await withDevice(device, async () => {
      progress('Checking target chip, configuration and readable blocks…');
      await device.reserve();
      const plan = await prepareLfCopy(
        device,
        frozen,
        setSwitch.checked
          ? {
              setPassword: true,
              password: password.value.replace(/\s/g, ''),
              oldPassword: oldPassword.value.replace(/\s/g, '')
            }
          : {}
      );
      if (controller.signal.aborted) {
        onProgress('Target check stopped · nothing written');
        return;
      }
      if (!plan.changes) {
        onProgress('Target already matches · verified without writing');
        return false;
      }
      detail.textContent = plan.warning
        ? plan.warning
        : `${plan.changes} ${plan.changes === 1 ? 'block will' : 'blocks will'} change. Keep this tag on the antenna until verification finishes.`;
      chip.hidden = false;
      renderLfChip(chip, plan.chip);
      if (!(await choose('Program this target?', '', 'Program & verify'))) {
        onProgress('Programming cancelled · nothing written');
        return;
      }
      heading.textContent = 'Programming tag';
      progress('Programming and verifying target… Keep it on the antenna.');
      await programLfCopy(device, plan);
      onProgress('RFID programmed · T55xx blocks written and verified');
      return true;
    });
  } finally {
    signal.removeEventListener('abort', stop);
    dialog.close();
    dialog.remove();
  }
}

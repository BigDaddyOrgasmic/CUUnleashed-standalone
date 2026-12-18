import { cardFamily, createCard, familyLabel, validateName } from '../library/model.mjs';
import { listCards, openLibrary, putCard } from '../library/store.mjs';
import { restoreDraft, serializeDraft } from '../documents/workspace.mjs';
import { ask } from './dialogs.mjs';

// The library lists the cards saved in this browser, saves the open Studio
// document and opens a saved card back into Studio.
export function libraryView({ run, notify, current, replace, open }) {
  const list = document.getElementById('library-list');
  const empty = document.getElementById('library-empty');
  const status = document.getElementById('library-status');
  const refreshButton = document.getElementById('library-refresh');
  const saveButton = document.createElement('button');
  saveButton.type = 'button';
  saveButton.id = 'save-library';
  saveButton.className = 'mini-action';
  saveButton.textContent = 'Save to library';
  document.querySelector('.studio-actions')?.append(saveButton);

  let db;
  let ready = false;
  let busy = false;
  let hasDocument = false;
  let opening = false;

  function paint() {
    saveButton.disabled = busy || !hasDocument || !ready;
    list.querySelectorAll('button').forEach((button) => {
      button.disabled = busy || opening;
    });
  }

  async function database() {
    if (!db) {
      db = await openLibrary();
    }
    return db;
  }

  function paintEmpty(heading, hint) {
    const title = document.createElement('strong');
    title.textContent = heading;
    const detail = document.createElement('p');
    detail.textContent = hint;
    empty.replaceChildren(title, detail);
    empty.hidden = false;
  }

  function paintCard(card) {
    const item = document.createElement('li');
    item.className = 'library-card';
    const button = document.createElement('button');
    button.type = 'button';
    const text = document.createElement('span');
    text.className = 'library-card-text';
    const name = document.createElement('strong');
    name.textContent = card.name;
    const meta = document.createElement('small');
    meta.textContent = familyLabel(card.family);
    text.append(name, meta);
    button.append(text);
    const go = document.createElement('span');
    go.className = 'library-card-go';
    go.setAttribute('aria-hidden', 'true');
    go.textContent = '›';
    button.append(go);
    button.onclick = () => openCard(card);
    item.append(button);
    return item;
  }

  async function openCard(card) {
    if (opening || busy) {
      return;
    }
    if (!(await replace())) {
      return;
    }
    opening = true;
    paint();
    try {
      await run(async (signal) => {
        const document = await restoreDraft(card.snapshot, signal);
        if (!document) {
          throw new Error('This saved card could not be opened');
        }
        document.name = card.name;
        open(document, `Opened “${card.name}” from the library · device slots are unchanged`);
      });
    } finally {
      opening = false;
      paint();
    }
  }

  async function refresh() {
    refreshButton.disabled = true;
    try {
      const cards = await listCards(await database());
      ready = true;
      list.replaceChildren(...cards.map(paintCard));
      if (cards.length) {
        empty.hidden = true;
        status.textContent = `${cards.length} saved ${cards.length === 1 ? 'card' : 'cards'}`;
      } else {
        paintEmpty('No saved cards yet', 'Save a Studio document to keep it in this browser.');
        status.textContent = '';
      }
    } catch {
      /* A later attempt may still reach storage. */
      db = undefined;
      ready = false;
      list.replaceChildren();
      paintEmpty('Library unavailable', 'This browser does not allow local storage.');
      status.textContent = '';
    } finally {
      refreshButton.disabled = false;
      paint();
    }
  }

  async function save() {
    const document = current();
    if (!document || busy) {
      return;
    }
    const name = await ask({
      title: 'Save to library',
      message: 'Keeps a copy in this browser. The device and its slots are unchanged.',
      initial: document.name,
      confirmLabel: 'Save',
      validateInput: validateName
    });
    if (name === null) {
      return;
    }
    const card = createCard({ name, family: cardFamily(document), snapshot: serializeDraft(document) });
    await run(async () => {
      await putCard(await database(), card);
      await refresh();
      notify(`Saved “${card.name}” to the library`);
    });
  }

  refreshButton.onclick = () => refresh();
  saveButton.onclick = () => save();

  return {
    refresh,
    save,
    setReady(documentOpen, working) {
      hasDocument = documentOpen;
      busy = working;
      paint();
    }
  };
}

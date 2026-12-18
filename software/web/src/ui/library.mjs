import { familyLabel } from '../library/model.mjs';
import { listCards, openLibrary } from '../library/store.mjs';

// The library lists the cards saved in this browser. Reading a card into Studio
// comes later; this view only proves the store and the empty state.
export function libraryView() {
  const list = document.getElementById('library-list');
  const empty = document.getElementById('library-empty');
  const status = document.getElementById('library-status');
  const refreshButton = document.getElementById('library-refresh');
  let db;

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
    const text = document.createElement('span');
    text.className = 'library-card-text';
    const name = document.createElement('strong');
    name.textContent = card.name;
    const meta = document.createElement('small');
    meta.textContent = familyLabel(card.family);
    text.append(name, meta);
    item.append(text);
    return item;
  }

  async function refresh() {
    refreshButton.disabled = true;
    try {
      const cards = await listCards(await database());
      list.replaceChildren(...cards.map(paintCard));
      if (cards.length) {
        empty.hidden = true;
        status.textContent = `${cards.length} saved ${cards.length === 1 ? 'card' : 'cards'}`;
      } else {
        paintEmpty('No saved cards yet', 'Save a Studio document to keep it in this browser.');
        status.textContent = '';
      }
    } catch {
      db = undefined;
      list.replaceChildren();
      paintEmpty('Library unavailable', 'This browser does not allow local storage.');
      status.textContent = '';
    } finally {
      refreshButton.disabled = false;
    }
  }

  refreshButton.onclick = () => refresh();

  return { refresh };
}

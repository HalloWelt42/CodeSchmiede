<script lang="ts">
  /*
   * Eigene Schale für das Telefon: schmaler Kopf, Inhalt in voller
   * Breite, Reiterleiste ganz unten. Höhe, Kopf, Fußleiste und sichere
   * Ränder kommen allein aus dem Rahmen des Appkerns
   * (appkern-oberflaeche/rahmen.css, data-rahmen); die Lösung stammt
   * von hier und ist dort die eine Wahrheit für alle Apps.
   */
  import { route } from '../../stores/RouteStore.svelte';
  import { theme } from '../../stores/ThemeStore.svelte';
  import { zugang } from '../../stores/ZugangStore.svelte';
  import { BEREICHE, istAktiv } from '../../navigation';
  import FassungsBand from '../FassungsBand.svelte';
  import Inhalt from '../Inhalt.svelte';

  const reiter = BEREICHE.filter((b) => b.telefon);
</script>

<div class="telefon" data-rahmen="app">
  <header class="t-kopf" data-rahmen="kopf">
    <div class="marke">
      <img class="zeichen" src="/symbol-frei.svg" alt="" />
      Codeschmiede
    </div>
    <div class="rechts">
      {#if zugang.konto}
        <button class="ikon" onclick={() => zugang.abmelden()} aria-label="Abmelden {zugang.konto.name}">
          <i class="fa-solid fa-right-from-bracket" aria-hidden="true"></i>
        </button>
      {/if}
      <button class="ikon" onclick={() => theme.toggle()} aria-label="Theme wechseln">
        <i class="fa-solid {theme.modus === 'dark' ? 'fa-sun' : 'fa-moon'}" aria-hidden="true"></i>
      </button>
    </div>
  </header>
  <FassungsBand />
  <main class="t-inhalt" data-rahmen="inhalt">
    <Inhalt />
  </main>
  <nav class="t-reiter" data-rahmen="fuss">
    {#each reiter as bereich (bereich.id)}
      <button class:aktiv={istAktiv(bereich, route.aktiv, route.kursId)} onclick={() => route.setze(bereich.id)}>
        <i class="fa-solid {bereich.icon}" aria-hidden="true"></i>
        {bereich.titel}
      </button>
    {/each}
  </nav>
</div>

<style>
  .telefon {
    background: var(--bg-card);
  }
  .t-kopf {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding-inline: var(--rahmen-rand);
    border-bottom: 1px solid var(--border);
  }
  .marke {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: var(--fs-lg);
    font-weight: 600;
  }
  .zeichen { height: 1.5em; width: auto; flex: none; }
  .rechts {
    display: flex;
    gap: var(--sp-2);
  }
  .t-inhalt {
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }
  .t-reiter {
    display: grid;
    grid-auto-flow: column;
    grid-auto-columns: minmax(0, 1fr);
    border-top: 1px solid var(--border);
    background: var(--bg-card);
  }
  .t-reiter button {
    height: 100%;
    min-width: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 3px;
    padding: 0;
    border: 0;
    border-radius: 0;
    background: transparent;
    color: var(--fg-dim);
    font-size: var(--fs-xs);
  }
  .t-reiter button i { font-size: 18px; }
  .t-reiter button:hover:not(:disabled) { background: transparent; }
  .t-reiter button.aktiv {
    color: var(--accent);
    box-shadow: inset 0 2px 0 var(--accent);
  }
</style>

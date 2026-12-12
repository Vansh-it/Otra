import { test } from 'node:test';
import assert from 'node:assert/strict';
import { explanations, explanationIds } from '../src/data/explanations';
import { glossary, glossaryFor } from '../src/data/glossary';
import {
  explanationDepth,
  setDepth,
  openExplanation,
  closeExplanation,
  openExplanationId,
  LocalExplanationProvider,
  plainTextForDepth,
} from '../src/services/explanations';
import type { SectionExplanation } from '../src/types/explanations';

test('registry supports a local explanation for every id', () => {
  assert.equal(explanationIds.length, Object.keys(explanations).length);
  for (const id of explanationIds) {
    const exp = LocalExplanationProvider.get(id);
    assert.ok(exp, `missing explanation ${id}`);
    assert.equal(exp!.id, id);
    assert.equal(exp!.section.length > 0, true, `${id} has a section label`);
    assert.equal(exp!.simple.length > 0, true, `${id} needs a simple body`);
    assert.equal(exp!.student.length > 0, true, `${id} needs a student body`);
    assert.equal(exp!.analyst.length > 0, true, `${id} needs an analyst body`);
  }
});

test('Times entry points resolve the content the panel needs', () => {
  for (const id of ['times.story', 'times.archive-year', 'times.archive-event']) {
    const exp = LocalExplanationProvider.get(id);
    assert.ok(exp, `missing ${id}`);
    assert.ok(exp!.simple.length > 0, `${id} needs fallback content`);
    assert.ok(exp!.sourceContext?.length, `${id} needs a source context`);
  }
});

test('every depth resolves a plain text body', () => {
  const exp = explanations['market.chart'];
  assert.equal(plainTextForDepth(exp, 'simple'), exp.simple);
  assert.equal(plainTextForDepth(exp, 'student'), exp.student);
  assert.equal(plainTextForDepth(exp, 'analyst'), exp.analyst);
});

test('plainTextForDepth appends labelled notice blocks in order', () => {
  const exp: SectionExplanation = {
    id: 'x',
    route: '/x',
    section: 'X',
    simple: 'Body.',
    student: 'Body.',
    analyst: 'Body.',
    whatShows: 'A.',
    whyItMatters: 'B.',
    whatToNotice: 'C.',
  };
  assert.equal(
    plainTextForDepth(exp, 'simple'),
    'Body. What this shows. A. Why it matters. B. What to notice. C.',
  );
});

test('plainTextForDepth omits absent notice blocks', () => {
  const exp: SectionExplanation = {
    id: 'x',
    route: '/x',
    section: 'X',
    simple: 'Body.',
    student: 'Body.',
    analyst: 'Body.',
  };
  assert.equal(plainTextForDepth(exp, 'analyst'), 'Body.');
});

test('every glossary term referenced by an explanation resolves', () => {
  for (const exp of explanationIds.map((id) => explanations[id])) {
    for (const term of exp.glossaryTerms ?? []) {
      assert.ok(glossaryFor(term), `${exp.id} references unknown glossary term ${term}`);
    }
  }
});

test('glossary exposes terms and short definitions', () => {
  const g = glossaryFor('percentile');
  assert.ok(g);
  assert.equal(g!.term, 'Percentile');
  assert.ok(g!.short.includes('80th'));
  for (const key of Object.keys(glossary)) {
    assert.ok(glossary[key].short.length > 0, `${key} has a short definition`);
  }
});

test('unknown ids return undefined from provider', () => {
  assert.equal(LocalExplanationProvider.get('does.not.exist'), undefined);
  assert.equal(LocalExplanationProvider.get(''), undefined);
});

test('explanation depth defaults to simple outside a browser', () => {
  let value;
  explanationDepth.subscribe((d) => (value = d))();
  assert.equal(value, 'simple');
});

test('setDepth updates the store and guards invalid values', () => {
  setDepth('analyst');
  let value;
  explanationDepth.subscribe((d) => (value = d))();
  assert.equal(value, 'analyst');
  setDepth('simple');
  explanationDepth.subscribe((d) => (value = d))();
  assert.equal(value, 'simple');
});

test('openExplanation and closeExplanation drive the global panel store', () => {
  openExplanation('market.chart');
  let open;
  openExplanationId.subscribe((v) => (open = v))();
  assert.equal(open, 'market.chart');
  openExplanation('world.map');
  openExplanationId.subscribe((v) => (open = v))();
  assert.equal(open, 'world.map');
  closeExplanation();
  openExplanationId.subscribe((v) => (open = v))();
  assert.equal(open, null);
});
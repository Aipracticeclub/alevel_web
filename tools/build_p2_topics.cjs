// Build Paper 2 topic suggestions from the extracted part prompts in dist/p2-parts.js.
// Run from the project root: node alevel_web/tools/build_p2_topics.cjs
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const root = path.resolve(__dirname, '..');
const source = path.join(root, 'dist', 'p2-parts.js');
const sandbox = { window: {} };
vm.runInNewContext(fs.readFileSync(source, 'utf8'), sandbox);
const questions = sandbox.window.P2_PARTS.questions;

const topics = [
  ['9.1', '9', 'Algorithm Design and Problem-solving', 'Computational Thinking Skills'],
  ['9.2', '9', 'Algorithm Design and Problem-solving', 'Algorithms'],
  ['10.1', '10', 'Data Types and Structures', 'Data Types and Records'],
  ['10.2', '10', 'Data Types and Structures', 'Arrays'],
  ['10.3', '10', 'Data Types and Structures', 'Files'],
  ['10.4', '10', 'Data Types and Structures', 'Introduction to Abstract Data Types (ADT)'],
  ['11.1', '11', 'Programming', 'Programming Basics'],
  ['11.2', '11', 'Programming', 'Constructs'],
  ['11.3', '11', 'Programming', 'Structured Programming'],
  ['12.1', '12', 'Software Development', 'Program Development Life cycle'],
  ['12.2', '12', 'Software Development', 'Program Design'],
  ['12.3', '12', 'Software Development', 'Program Testing and Maintenance'],
].map(([id, section, sectionTitle, title]) => ({ id, section, sectionTitle, title }));

// Rules use the assessed subquestion prompt only. Shared parent context is omitted to
// avoid assigning topics mentioned elsewhere in a multipart question.
const rules = [
  ['10.4', /\b(stack|queue|linked list|abstract data type|adt)\b/i],
  ['10.3', /\b(text file|file pointer|end[- ]of[- ]file|open.{0,30}text file|write.{0,30}text file|read.{0,30}text file)\b/i],
  ['10.2', /\b(array|bubble sort|linear search|two[- ]dimensional array)\b/i],
  ['10.1', /\b(record|data type|identifier table|field type)\b/i],
  ['12.3', /\b(white[- ]box testing|black[- ]box testing|test plan|test data|test cases?|normal data|boundary data|erroneous data|debug|maintenance)\b/i],
  ['12.2', /\b(structure chart|program design|design notation|module.{0,25}chart|chart.{0,25}module|modules.{0,50}chart|chart.{0,50}modules|labelling.{0,30}chart)\b/i],
  ['12.1', /\b(program development life cycle|systems life cycle|waterfall|rapid application development|\brad\b|development life cycle)\b/i],
  ['11.3', /\b(procedure|function|parameter|local variable|global variable|modular|subroutine)\b/i],
  ['11.2', /\b(iteration|selection|loop|repeat until|while loop|for loop|nested loop|if statement|case statement)\b/i],
  ['11.1', /\b(program code|programming language|declare.{0,25}variable|variable declaration|built[- ]in function|library routine|library routines)\b/i],
  ['9.1', /\b(decomposition|abstraction|computational thinking|abstract model)\b/i],
  ['9.2', /\b(trace table|flowchart|structured english|algorithm design)\b/i],
];

const byId = {};
const legacyById = {};
const advancedById = {};
const olderSyllabusById = {};
for (const question of questions) {
  const prompt = question.promptText || question.text || '';
  const matches = rules.filter(([, pattern]) => pattern.test(prompt)).map(([id]) => id);
  if (matches.length) byId[question.id] = [...new Set(matches)].slice(0, 2);

  // Older papers often require named languages. Those code-format requirements are
  // legacy relative to the 2027–29 pseudocode-only Paper 2 format.
  if (/\b(Visual Basic|Pascal|Python|Java|VB)\b/i.test(prompt)) {
    legacyById[question.id] = 'Assessed code-format prompt; 2027–29 Paper 2 specifies pseudocode.';
    if (!byId[question.id]) byId[question.id] = ['11.1'];
  }
  const advanced = [];
  if (/\b(binary tree|insertion sort|binary search)\b/i.test(prompt)) advanced.push('19.1 Algorithms');
  if (/\brecursion\b/i.test(prompt)) advanced.push('19.2 Recursion');
  if (advanced.length) advancedById[question.id] = advanced;
  if (/\b(binary file|IDE|integrated development environment|compiler|interpreter)\b/i.test(prompt)) {
    olderSyllabusById[question.id] = 'Outside the current Paper 2 taxonomy; classify against the applicable older syllabus if retained.';
  }
}

// Prompt-reviewed mappings from representative official Paper 2 examples.
Object.assign(byId, {
  '9618_w22_21-q2-b': ['9.1'],
  '9618_w22_22-q7-b': ['10.2'],
  '9618_w22_21-q1-a': ['11.1'],
  '9618_w23_22-q7-a': ['12.2'],
  '9608_s21_22-q1-c': ['10.3'],
});

const result = {
  topics,
  byId,
  legacyById,
  advancedById,
  olderSyllabusById,
  source: {
    syllabus: 'Cambridge International AS & A Level Computer Science 9618, 2027–2029, version 3 (October 2026)',
    syllabusUrl: 'https://www.cambridgeinternational.org/Images/721397-2027-2029-syllabus.pdf',
    comparisonSyllabus: 'Cambridge International AS & A Level Computer Science 9618, 2026, version 2 (December 2025)',
    comparisonUrl: 'https://www.cambridgeinternational.org/Images/697372-2026-syllabus.pdf',
    checkedOn: '2026-12-11',
    classificationStatus: 'suggested',
  },
};
const output = path.join(root, 'dist', 'p2-topics.js');
fs.writeFileSync(output, `window.P2_TOPICS=${JSON.stringify(result)};\n`, 'utf8');

const topicCounts = {};
for (const ids of Object.values(byId)) for (const id of ids) topicCounts[id] = (topicCounts[id] || 0) + 1;
console.log(JSON.stringify({
  records: questions.length,
  classified: Object.keys(byId).length,
  unclassified: questions.length - Object.keys(byId).length,
  legacyCodeFormatPrompts: Object.keys(legacyById).length,
  advancedPrompts: Object.keys(advancedById).length,
  olderSyllabusPrompts: Object.keys(olderSyllabusById).length,
  topicCounts,
}, null, 2));

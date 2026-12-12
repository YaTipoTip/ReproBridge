import { formatTotal } from './format.js';
const sample = [1, 2, 3];
const greeting = 'Welcome to the demo';
console.log(greeting);
const actual = formatTotal(12.5);
if (actual !== '12.50') throw new Error(`RB-DECIMAL-001: expected 12.50, received ${actual}`);
console.log('OK');

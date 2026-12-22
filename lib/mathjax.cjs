// One request per line. Only the TeX parser sees card text. No HTML input,
// network loader, dynamic TeX packages, or external LaTeX process.
const {mathjax} = require('mathjax-full/js/mathjax.js');
const {TeX} = require('mathjax-full/js/input/tex.js');
const {SVG} = require('mathjax-full/js/output/svg.js');
const {liteAdaptor} = require('mathjax-full/js/adaptors/liteAdaptor.js');
const {RegisterHTMLHandler} = require('mathjax-full/js/handlers/html.js');
require('mathjax-full/js/input/tex/ams/AmsConfiguration.js');
require('mathjax-full/js/input/tex/mhchem/MhchemConfiguration.js');
const {Resvg} = require('@resvg/resvg-js');
const readline = require('node:readline');

const adaptor = liteAdaptor();
RegisterHTMLHandler(adaptor);
const tex = new TeX({
    packages: ['base', 'ams', 'mhchem'],
    formatError: (_, error) => { throw error; },
});
const document = mathjax.document('', {
    InputJax: tex,
    OutputJax: new SVG({fontCache: 'none'}),
});

function render(source) {
    tex.reset();
    const node = document.convert(source, {display: true});
    const svg = adaptor.firstChild(node);
    const [, , w, h] = adaptor.getAttribute(svg, 'viewBox').split(/\s+/).map(Number);
    // MathJax SVG uses 1000 units per em. Reserve vertical space for padding.
    const scale = Math.min(0.020, 428 / w, 148 / h);
    if (!(w > 0 && h > 0 && scale >= 0.008))
        throw Error('empty or too large for 428 x 148 pixels');
    const width = Math.ceil(w * scale), height = Math.ceil(h * scale);
    adaptor.setAttribute(svg, 'width', String(width));
    adaptor.setAttribute(svg, 'height', String(height));
    const xml = adaptor.outerHTML(svg);
    if (/<text\b/.test(xml))
        throw Error('missing MathJax glyph, keep prose outside the formula');
    const {pixels} = new Resvg(xml, {font: {loadSystemFonts: false}}).render();
    const mask = Buffer.alloc(width * height);
    for (let i = 0; i < mask.length; i++)
        mask[i] = pixels[i * 4 + 3];
    if (!mask.some(value => value))
        throw Error('blank formula');
    return {width, height, alpha: mask.toString('base64')};
}

readline.createInterface({input: process.stdin}).on('line', line => {
    try {
        console.log(JSON.stringify(render(JSON.parse(line))));
    } catch (error) {
        console.log(JSON.stringify({error: String(error.message || error).slice(0, 200)}));
    }
});

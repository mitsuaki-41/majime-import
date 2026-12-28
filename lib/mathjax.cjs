// One request per line. Only the TeX parser sees card text. No HTML input,
// network loader, dynamic TeX packages, or external LaTeX process.
// STIX2 splits its SVG paths into local ranges loaded on demand.
require('@mathjax/src/js/util/asyncLoad/node.js');
const {MathJaxStix2Font} = require('@mathjax/mathjax-stix2-font/js/svg.js');
const {mathjax} = require('@mathjax/src/js/mathjax.js');
const {TeX} = require('@mathjax/src/js/input/tex.js');
const {SVG} = require('@mathjax/src/js/output/svg.js');
const {liteAdaptor} = require('@mathjax/src/js/adaptors/liteAdaptor.js');
const {RegisterHTMLHandler} = require('@mathjax/src/js/handlers/html.js');
require('@mathjax/src/js/input/tex/ams/AmsConfiguration.js');
require('@mathjax/src/js/input/tex/mhchem/MhchemConfiguration.js');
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
    OutputJax: new SVG({fontCache: 'none', fontData: MathJaxStix2Font}),
});

async function render(source) {
    tex.reset();
    const node = await document.convertPromise(source, {display: true});
    const svg = adaptor.firstChild(node);
    const [, , w, h] = adaptor.getAttribute(svg, 'viewBox').split(/\s+/).map(Number);
    // MathJax SVG uses 1000 units per em. Reserve vertical space for padding.
    const scale = Math.min(0.020, 428 / w, 148 / h);
    if (!(w > 0 && h > 0 && scale >= 0.008))
        throw Error('empty or too large for 428 x 148 pixels');
    const width = Math.ceil(w * scale), height = Math.ceil(h * scale);
    adaptor.setAttribute(svg, 'width', String(width));
    adaptor.setAttribute(svg, 'height', String(height));
    // MathJax 4 includes TeX in data-latex. Escape inequalities for the SVG parser.
    const xml = adaptor.serializeXML(svg);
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

async function main() {
    const lines = readline.createInterface({input: process.stdin});
    for await (const line of lines) {
        try {
            console.log(JSON.stringify(await render(JSON.parse(line))));
        } catch (error) {
            console.log(JSON.stringify({error: String(error.message || error).slice(0, 200)}));
        }
    }
}

main();

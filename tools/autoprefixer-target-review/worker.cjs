// Transform the provided stylesheet with one pinned, built-in PostCSS plugin.
const { readFileSync } = require('node:fs');

async function main() {
    const [browser, property] = process.argv.slice(2);
    const root = '/runtime/node_modules/';
    if (require(root + 'autoprefixer/package.json').version !== '10.7.1' ||
        require(root + 'postcss/package.json').version !== '8.5.34') {
        throw new Error('The runtime version does not match the reviewed lock.');
    }
    const postcss = require(root + 'postcss');
    const autoprefixer = require(root + 'autoprefixer');
    const source = readFileSync(0, 'utf8');
    const options = { overrideBrowserslist: [browser], ignoreUnknownVersions: false };
    const result = await postcss([autoprefixer(options)]).process(source, { from: undefined, map: false });
    let declarations = 0;
    result.root.walkDecls(property, () => { declarations += 1; });
    const passed = declarations > 0;
    console.log(JSON.stringify({
        status: passed ? 'passed' : 'required-property-missing',
        version: '10.7.1', target: browser, property, declarations,
    }));
    process.exitCode = passed ? 0 : 1;
}

main().catch(() => {
    console.log(JSON.stringify({ status: 'unavailable', reason: 'CSS or browser target could not be processed.' }));
    process.exitCode = 2;
});

import assert from 'node:assert/strict';

export function verifyMediaLicense(asset) {
  assert.match(asset.sourcePage, /^https:\/\/commons\.wikimedia\.org\//);
  assert.match(asset.license, /^(CC BY(?:-SA)? (?:[1-4]\.0|2\.5)|CC0|Public domain|Copyrighted free use)$/);
  assert.ok(asset.artist && !/<[^>]+>/.test(asset.artist));
  assert.match(asset.licenseUrl, /^https?:\/\//);
  if (asset.license === 'Copyrighted free use') {
    assert.equal(asset.licenseUrl,'https://commons.wikimedia.org/wiki/Template:Copyrighted_free_use');
    assert.deepEqual(asset.permissionEvidence,{template:'Copyrighted free use',credit:'Own work',attributionRequired:false});
    assert.ok(asset.categories.split('|').includes('Copyrighted free use'));
  }
}

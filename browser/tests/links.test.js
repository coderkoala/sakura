/** Which links only show a page (SPEC-browser.md, rule 8), judged by name and address. Needs no browser. */
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { isPlainLink } from '../page.js';

const plain = ([name, href]) => isPlainLink({ tag: 'a', href, labels: [name], scripted: false, download: false, role: '' });

/** Following one of these could change something, so each needs an approval of its own. */
const CHANGES = [
    ['Book', 'https://rooms.test/book?room=5'], ['Book now', 'https://fly.test/book/123'], ['Delete', 'https://mail.test/message/5'], ['Remove', 'https://x.test/items/5/delete'],
    ['x', 'https://x.test/items/5/delete'], ['Sign out', 'https://x.test/signout'], ['Bye', 'https://x.test/logout'], ['Unsubscribe from our newsletter', 'https://news.test/unsubscribe.html'],
    ['Yes', 'https://x.test/confirm?token=1'], ['Cancel booking', 'https://fly.test/booking/5'], ['Cancel order', 'https://shop.test/o/5'], ['Close accounts', 'https://bank.test/a/5'], ['Bye', 'https://fly.test/cancel-bookings'],
    ['Pay', 'https://x.test/pay/5'], ['▲', 'https://x.test/vote?up=5'], ['Accept', 'https://x.test/invite/9'], ['Go', 'https://x.test/do?action=delete&id=5'], ['Go', 'https://x.test/do?action=book&id=5'],
    ['Reserve', 'https://x.test/r/5'], ['Post', 'https://x.test/p/5'], ['Order', 'https://shop.test/o/5'], ['Issue refund', 'https://shop.test/r/5'], ['Release hold', 'https://x.test/h/5'], ['Archive', 'https://mail.test/m/5'],
];
/** These have the same words in them, as things: a card for each would only teach the user to approve without reading. */
const SHOWS = [
    ['Fix crash on start', 'https://git.test/x/y/issues/12'], ['Why we moved', 'https://blog.test/post/why-we-moved'], ['Why we moved', 'https://blog.test/posts/why-we-moved'], ['Your orders', 'https://shop.test/orders'],
    ['Lamp, 2 pieces', 'https://shop.test/order/1234'], ['2026', 'https://news.test/archive/2026'], ['Karnali Blues', 'https://library.test/book-karnali-blues.html'], ['Karnali Blues', 'https://library.test/books/12'],
    ['Releases', 'https://git.test/x/releases'], ['Version 1.2', 'https://git.test/x/release/1.2'], ['Saved articles', 'https://news.test/saved'], ['Uploading files', 'https://x.test/help/uploading-files'],
    ['New this month', 'https://library.test/new'], ['Edit history', 'https://wiki.test/history'], ['Next', 'https://x.test/list?page=2'],
];

test('8. links that could change something are not followed as if they only looked', () => {
    assert.deepEqual(CHANGES.filter(plain), []);
});

test('8. links with the same words as things need no approval of their own', () => {
    assert.deepEqual(SHOWS.filter((link) => !plain(link)), []);
});

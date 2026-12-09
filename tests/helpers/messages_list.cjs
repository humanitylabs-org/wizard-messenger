'use strict';
// The Messages list's ways in, shared by the browser tests (issue 711: one list UI at every size, so a test reaches
// Settings, New message and the tabs the same way on a phone and on the desktop). `page` may be a Page or a Frame.
//   Settings:     Filter ▴ (the bar's last tab) > Settings and more > Settings
//   New message:  .u-ml-compose in the list's top bar (also the n key)
//   All / Unread: .u-ml-tab[data-tab=all|unread] in the bar
const ML = {bar: '#u-ml-tabs', compose: '.u-ml-compose', search: '.u-ml-search', filter: '.u-ml-pick', tab: id => `.u-ml-tab[data-tab="${id}"]`};

async function openInboxMenu(page) {
  await page.locator(ML.filter + ':visible').first().click();
  await page.locator('.u-fm-more').click();
  await page.locator('.u-menu.u-inbox-menu').waitFor({timeout: 5000});
}

async function openSettings(page) {
  await openInboxMenu(page);
  await page.locator('.u-menu.u-inbox-menu').getByRole('menuitem', {name: /^Settings/}).first().click();
}

module.exports = {ML, openInboxMenu, openSettings};

import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const require=createRequire(import.meta.url);
const {chromium}=require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const browser=await chromium.launch({headless:true,executablePath:process.env.EDGE_PATH || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',args:['--allow-file-access-from-files']});
try {
 const page=await browser.newPage();
 const path=process.argv[2]||'alevel_web/dist/index.html';
 await page.goto(new URL(path,`file:///${process.cwd().replaceAll('\\','/')}/`).href);
 await page.waitForFunction(()=>window.libraryReady===true,{timeout:60000});
 const counts={};
 for(const value of ['9608|1','9608|2','9618|1','9618|2']){
  await page.locator('#syllabus').selectOption(value);
  counts[value]=await page.evaluate(()=>window.libraryState.questions.filter(q=>q._paper&&`${q._paper.syllabus}|${String(q._paper.component)[0]}`===document.querySelector('#syllabus').value).length);
  assert(counts[value]>0,`${value} has no questions`);
 }
 await page.locator('#syllabus').selectOption('9618|2');
 await page.locator('#search').fill('library routines'); await page.locator('#search-form button[type=submit]').click();
 await page.waitForTimeout(500);
 const searchText=await page.locator('#results').innerText();assert(searchText.toLowerCase().includes('library routines'),'search did not find library routines');
 await page.locator('#results button').first().click();
 await page.locator('#reader').waitFor({state:'visible'});
 const qp=page.locator('#reader a[href*="_qp_2"]');
 const ms=page.locator('#question-mark-scheme');
 assert(await qp.count(),'question paper PDF link missing');assert(await ms.count(),'mark scheme control missing');
 console.log(JSON.stringify({ok:true,counts,search:'library routines matched',questionPaperLink:await qp.getAttribute('href'),markSchemeControl:true}));
} finally {await browser.close()}


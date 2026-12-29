'use strict';
// Optional owner-run test. Only the two synthetic rooms created here are eligible.
const {chromium}=require('playwright');
const {spawn}=require('node:child_process');
const {createInterface}=require('node:readline');
const assert=require('node:assert/strict');
const path=require('node:path');

async function run(){
  const server=spawn('python',['-B',path.join(__dirname,'review_demo.py')],
    {cwd:__dirname,stdio:['ignore','pipe','inherit'],windowsHide:true});
  const urls=[];
  let browser;
  const timeout=setTimeout(()=>server.kill(),120000);
  try{
    for await(const line of createInterface({input:server.stdout})){
      const match=line.match(/^(?:Complete review|Stop and reload) (http:\/\/127\.0\.0\.1:\d+\/#[a-f0-9]{32})$/);
      if(match)urls.push(match[1]);
      if(urls.length===2)break;
    }
    assert.equal(urls.length,2);
    const origin=new URL(urls[0]).origin;
    assert.equal(new URL(urls[1]).origin,origin);
    browser=await chromium.launch({headless:true});
    for(const [i,url] of urls.entries()){
      const page=await browser.newPage({viewport:{width:i?390:1366,height:850},serviceWorkers:'block'});
      page.setDefaultTimeout(8000);
      const failures=[],requests=[];
      page.on('pageerror',error=>failures.push(error.name));
      await page.route('**/*',route=>{
        const r=route.request(), dest=new URL(r.url());
        if(dest.origin!==origin)return route.abort();
        if(dest.pathname==='/api/consult')requests.push(r.postDataJSON().request_id);
        return route.continue();
      });
      const open=()=>page.locator('#m-council').click();
      const root=page.locator('#dc-root');
      const checks=root.locator('input[type=checkbox]');
      async function approve(){
        await page.locator('#dc-send').waitFor();
        assert.ok(await checks.count()>0);
        for(const box of await checks.all()){
          assert.equal(await box.isChecked(),false);
          await box.check();
        }
      }
      await page.goto(url);
      await open();
      await page.locator('#dc-question').fill(i?'delay-test':'Validate a restore drill');
      await page.locator('#dc-create').click();
      await approve();
      await page.reload();
      await open();
      for(const stage of ['Independent reviews','Peer critiques','Final votes']){
        await page.locator('#dc-send').filter({hasText:stage}).waitFor();
        await approve();
        assert.ok(await page.locator('html').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
        await page.locator('#dc-send').press('Enter');
        await page.keyboard.press('Enter');
      }
      if(i){
        await page.locator('#cancel').click();
        await open();
        await page.locator('#dc-stop').click();
        await root.getByText(/Stopped\. Later/).waitFor();
        await page.reload();
        await open();
        const deadline=Date.now()+35000;
        while(await root.getByText(/Late receipt/).count()<2&&Date.now()<deadline){
          await page.locator('#dc-refresh').click();
          await page.waitForTimeout(600);
        }
        assert.equal(await root.getByText(/Late receipt/).count(),2);
        assert.equal(await root.getByText(/Majority for/).count(),0);
      }else{
        await root.getByText(/2 approve.*1 revise.*0 abstain/).waitFor();
        await page.locator('#dc-challenge').click();
        await approve();
        assert.equal(requests.length,9);
        await page.locator('#dc-send').click();
        await root.getByText(/Challenge round complete/).waitFor();
        await page.locator('#dc-outcome').selectOption('defer');
        await page.locator('#dc-citation').selectOption({index:1});
        await page.locator('#dc-reason').fill('Repeat the restore on a second machine.');
        await page.locator('#dc-preview').click();
        await page.locator('#dc-record').click();
        await root.getByText(/Local decision.*defer/).waitFor();
        await page.reload();
        await open();
        await root.getByText(/Local decision.*defer/).waitFor();
        assert.equal(await root.locator('#dc-record,#dc-challenge,#dc-send').count(),0);
      }
      assert.deepEqual(failures,[]);
      assert.equal(requests.length,i?9:12);
      assert.equal(new Set(requests).size,i?9:12);
      await page.close();
    }
    console.log('Synthetic desktop and narrow Chromium checks passed.');
  }finally{
    clearTimeout(timeout);
    if(browser)await browser.close();
    server.kill();
  }
}
run().catch(e=>{console.error(e);process.exitCode=1});

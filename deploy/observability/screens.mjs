// Native UI acceptance on the synthetic comparison only. Credentials never reach an artifact.
import { chromium } from "../../frontend/node_modules/playwright/index.mjs";
import fs from "node:fs";
import {randomBytes} from "node:crypto";
import path from "node:path";
const records = process.argv[2];
if (!records) throw new Error("Pass the synthetic comparison.json from verify_fixture.py");
const links = JSON.parse(fs.readFileSync(records)).detail.links;
const dir = "data/observability/deployment";
const env = name => Object.fromEntries(fs.readFileSync(path.join(dir,name),"utf8").trim().split("\n").map(line=>[line.slice(0,line.indexOf("=")),line.slice(line.indexOf("=")+1)]));
const evidence = "docs/history/design/47-records";
const browser = await chromium.launch();
try {
  for (const dest of ["phoenix","langfuse"]) {
    const page = await browser.newPage({viewport:{width:1500,height:1000}, deviceScaleFactor:1});
    const base = dest === "phoenix" ? "http://127.0.0.1:6047" : "http://localhost:3047";
    await page.goto(base);
    const lf = env(".env"), px = env("phoenix.env");
    await page.locator('input[type=email], input[name=email]').first().fill(dest==="phoenix" ? "admin@localhost" : lf.LANGFUSE_INIT_USER_EMAIL);
    const passwordFile = path.join(dir, "phoenix-team.password");
    const pxPassword = fs.existsSync(passwordFile) ? fs.readFileSync(passwordFile,"utf8") : px.PHOENIX_DEFAULT_ADMIN_INITIAL_PASSWORD;
    await page.locator('input[type=password]').first().fill(dest==="phoenix" ? pxPassword : lf.LANGFUSE_INIT_USER_PASSWORD);
    await page.getByRole("button",{name:dest==="phoenix" ? "Log In" : "Sign in",exact:true}).click();
    await page.waitForURL(url=>!url.pathname.includes("login") && !url.pathname.includes("sign-in"),{timeout:15000});
    if (dest === "phoenix") {
      await page.waitForTimeout(500);
      if (page.url().includes("reset-password")) {
        const password = randomBytes(30).toString("base64url")+"A9";
        const fields = page.locator('input[type=password]');
        await fields.first().fill(pxPassword);
        await fields.nth(1).fill(password);
        await fields.nth(2).fill(password);
        await page.getByRole("button",{name:"Reset Password",exact:true}).click();
        await page.waitForURL(url=>!url.pathname.includes("reset-password"));
        fs.writeFileSync(passwordFile,password,{mode:0o600,flag:"wx"});
        if (page.url().includes("login")) {
          await page.locator('input[type=email]').fill("admin@localhost");
          await page.locator('input[type=password]').fill(password);
          await page.getByRole("button",{name:"Log In",exact:true}).click();
          await page.waitForURL(url=>!url.pathname.includes("login"));
        }
      }
    }
    for (const l of links.filter(l=>l.destination===dest)) {
      if (!l.url.startsWith(base+"/")) throw new Error("Loopback trace required");
      await page.goto(l.url);
      await page.waitForTimeout(1200);
      console.log(dest, page.url(), (await page.locator("body").innerText()).slice(0,650));
      await page.getByText("PrivFrame",{exact:true}).filter({visible:true}).first().waitFor({timeout:10000});
      await page.waitForTimeout(750);
      console.log(dest,l.level,page.url(),(await page.locator("body").innerText()).slice(-220));
      await page.screenshot({path:`${evidence}/${dest}-${l.level}.png`});
    }
    await page.close();
  }
} finally {await browser.close();}

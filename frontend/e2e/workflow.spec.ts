import { expect, test } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

// Writes synthetic documents, jobs, decisions and reports. Never point this at
// production. The explicit opt-in avoids leaving test data in a normal workspace.
test.skip(process.env.E2E_ALLOW_WRITES !== '1', 'Requires an isolated test workspace and E2E_ALLOW_WRITES=1')
test('login → CSV uploads → real queued reconciliation → review → report → audit', async ({ page }) => {
  const email = process.env.E2E_EMAIL
  const password = process.env.E2E_PASSWORD
  if (!email || !password) throw new Error('Provide E2E_EMAIL and E2E_PASSWORD for the isolated administrator.')
  const nonce = Date.now()
  const fixtures = [
    ['purchase_orders.csv','PURCHASE_ORDER'],
    ['goods_receipts.csv','GOODS_RECEIPT'],
    ['invoices.csv','INVOICE'],
    ['resubmissions.csv','INVOICE'],
  ]
  await page.goto('/')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button',{name:'Sign in'}).click()
  await expect(page.getByRole('heading',{name:'Workspace overview'})).toBeVisible()
  await page.getByRole('link',{name:'Documents',exact:true}).click()
  for (const [filename, kind] of fixtures) {
    const buffer = readFileSync(resolve('../data/synthetic/three_way',filename))
    const name = `e2e-${nonce}-${filename}`
    await page.getByLabel('Document type').selectOption(kind)
    await page.getByLabel('File',{exact:true}).setInputFiles({name,mimeType:'text/csv',buffer})
    await page.getByRole('button',{name:'Upload',exact:true}).click()
    await expect(page.getByRole('link',{name,exact:true})).toBeVisible()
    await page.getByRole('checkbox',{name:`Select ${name}`,exact:true}).check()
  }
  await expect(page.getByText('4 selected',{exact:true})).toBeVisible()
  await page.getByRole('button',{name:'Start reconciliation'}).click()
  const selectedJob = page.locator('section').filter({has:page.getByRole('heading',{name:'Selected job',exact:true})})
  await expect(selectedJob.getByText('Succeeded',{exact:true})).toBeVisible({timeout:60000})
  await selectedJob.getByRole('link',{name:'Open result'}).click()
  await expect(page.getByRole('heading',{name:/Run #/})).toBeVisible()
  const metrics = page.locator('.metrics')
  // Known fixture totals, not a browser-generated calculation.
  await expect(metrics.locator('.metric').nth(0)).toContainText('13')
  await expect(metrics.locator('.metric').nth(1)).toContainText('6')
  await expect(metrics.locator('.metric').nth(2)).toContainText('7')
  await page.getByRole('button',{name:'Review finding'}).first().click()
  await page.getByLabel('Review note').fill('Reviewed against synthetic source records.')
  await page.getByRole('checkbox',{name:/I understand this is a final review/}).check()
  await page.getByRole('button',{name:'Save final decision'}).click()
  await expect(page.getByText('Final review recorded.')).toBeVisible()
  await page.getByRole('tab',{name:'Reports'}).click()
  await page.getByRole('button',{name:'Generate report'}).click()
  await expect(page.getByText('Report snapshot saved.')).toBeVisible()
  await page.getByRole('link',{name:/Report #/}).first().click()
  await expect(page.getByText(/6 of 13 invoice submissions matched/)).toBeVisible()
  await page.getByRole('link',{name:'Audit trail'}).click()
  await expect(page.getByText('Report Created',{exact:true}).first()).toBeVisible()
  await expect(page.getByText('Anomaly Reviewed',{exact:true}).first()).toBeVisible()
  await expect(page.getByText('Reconciliation Created',{exact:true}).first()).toBeVisible()
  await page.getByRole('button',{name:'Sign out'}).click()
  await expect(page.getByRole('heading',{name:'Welcome back'})).toBeVisible()
})

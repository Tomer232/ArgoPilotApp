// The grower's path, in a real browser: the overview, then North block's plan for today.
import { expect, test } from "@playwright/test";

test("a grower opens North block and sees today's answer", async ({ page }) => {
  await page.goto("/");

  // Each plot card ends with an "Open plan" link whose full name carries the plot's name.
  await page.getByRole("link", { name: "Open plan for North block" }).click();
  await expect(page).toHaveURL(/\/plots\/[0-9a-f-]+$/);

  // Today's card says one of the two answers. "Water for" and the run time ("38 min",
  // "1 h 5 min") are two lines on the screen, so the card's text is checked as a whole too.
  const today = page.getByRole("region", { name: /^Today/ });
  const answer = today
    .getByText("Water for", { exact: true })
    .or(today.getByText("No irrigation today", { exact: true }));
  await expect(answer).toBeVisible();
  await expect(today).toContainText(/Water for\s*\d+ (h|min)|No irrigation today/);

  // The seeded plot has no photo yet.
  await expect(page.getByText("No photo of this plot yet.")).toBeVisible();
});

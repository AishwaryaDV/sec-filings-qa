# Real-client test (MCP)

Five questions asked through **Claude Code** acting as the MCP client, on 2026-12-07, the same
way as Project A's client test. Claude Code connects to `secqa-mcp` over stdio exactly as Claude
Desktop or Cursor would; it was used because this machine has no desktop app. Each question ran in
a fresh session with only this server's three tools allowed:

```bash
claude -p "Use the sec-filings-qa tools to answer from the SEC filings, citing the sec.gov links: <question>" \
  --mcp-config mcp.json --strict-mcp-config \
  --allowedTools "mcp__sec-filings-qa__list_companies,mcp__sec-filings-qa__search_filings,mcp__sec-filings-qa__get_section"
```

`mcp.json` holds the same `mcpServers` block as the README's client snippet. The answers below are
verbatim, cut where marked.

**What it showed:** all five were handled correctly. Every answer cited sec.gov links from the
passages; the comparison covered both companies from their own filings; the headcount came from
the newest filing (FY2026, not FY2025); `get_section` returned Under Armour's whole Item 1C; and
Tesla was reported as not indexed, with the list of what is.

**What it found:** for Tesla, the client also ran a plain search to be sure and noticed that a
question naming no indexed company searches all ten filings sets. The tool's reply says so
("Searched all companies"), but a client could still mistake those passages for an answer. The
web app refuses such questions in code; the MCP tool leaves the judgement to the client's model,
which here made the right call. Noted as a known behaviour rather than changed.


## Q1: What does Target say about supply chain risk?

All passages below are from Target Corporation's 10-K for the fiscal year ending Jan 31, 2026: https://www.sec.gov/Archives/edgar/data/27419/000002741926000016/tgt-20260131.htm

## Target on supply chain risk

**It's a named risk factor.** Target groups this under the Item 1A heading *"Changes in our relationships with our vendors or other companies, changes in tax or trade policy, interruptions in our operations or supply chain, and increased commodity or supply chain costs could adversely affect our reputation and results of operations,"* with a dedicated "Supply Chain and Third-Party Risks" subsection.

**Dependence on third parties.** Target says it "is dependent on our vendors, independent contractors, and other third parties (including common carriers) to supply merchandise to our distribution centers, stores, and guests." If the replenishment and fulfillment network malfunctions, a vendor fails to deliver, or carriers can't provide capacity "as has happened in the past," the company "could experience merchandise out-of-stocks, delays in shipping and receiving merchandise, and increased costs."

**Import concentration is the core exposure.** Roughly **one-half of the merchandise Target offers is sourced from outside the U.S., with China the single largest source of imported goods** (Item 1 Business and Item 1A). Its global sourcing operations run from offices in 13 countries, and Target is importer of record for most owned/exclusive merchandise — so it carries customs classification, valuation, and duty-payment responsibility itself.


_(cut)_


## Q2: Compare Ford and GM on electric vehicles.

## Ford vs. GM on electric vehicles — FY2025 10-Ks

Sources: [Ford 10-K, FY ending Dec 31 2025](https://www.sec.gov/Archives/edgar/data/37996/000003799626000015/f-20251231.htm) · [GM 10-K, FY ending Dec 31 2025](https://www.sec.gov/Archives/edgar/data/1467858/000146785826000013/gm-20251231.htm)

### The shared story
Both filings describe the same 2025 shock: industrywide EV adoption came in below plan, and U.S. policy changes — termination of consumer EV tax incentives and reduced stringency of emissions/fuel-economy standards — slowed demand further. Both responded by cutting EV capacity and taking multi-billion-dollar charges, and both say their near-term profits rest on large ICE trucks and SUVs. Ford adds that waning policy support for EVs left "excess supply in that market segment," driving competitive pricing actions (Ford, Item 1).

### Where they differ

**Tone on their own EV position.** GM frames its EV business as a genuine success being resized: "Our EV portfolio has achieved significant market growth with strong positioning in the U.S. market," naming the Chevrolet Equinox EV, Cadillac LYRIQ, Cadillac ESCALADE IQ and GMC Sierra EV as bringing new customers and increasing EV market share, with China NEVs contributing to its China turnaround (GM, Item 1). Ford's language is retrenchment: it "recently scaled back our EV investments to redeploy that capital to other areas of the business" while still intending to invest in electrification and software (Ford, Item 1A).

**How deep the cuts went.** This is the sharpest contrast. GM calls its reassessment *complete* and explicitly protective of the current lineup: "Our strategic realignment of EV capacity does not impact today's retail portfolio of Chevrolet, GMC, and Cadillac EVs currently in production, and we expect these models to remain available to consumers" (GM, Item 7). Ford, in December 2025, cancelled three previously planned EVs and **ended production of the current-generation F-150 Lightning** (Ford, Item 7).

**The charges.**

| | Ford | GM |
|---|---|---|

_(cut)_


## Q3: How many employees does Nike have, according to its latest 10-K?

**Approximately 73,000 employees worldwide**, as of May 31, 2026.

From NIKE's latest indexed 10-K (fiscal year ending May 31, 2026), Item 1 Business, under "Employee Base":

> "As of May 31, 2026, we had approximately 73,000 employees worldwide, including retail and part-time employees. We also utilize independent contractors and temporary personnel to supplement our workforce."

The filing also notes most employees are not represented by unions, except certain employees in the EMEA and APLA geographies.

Source: [NIKE, Inc. FY2026 10-K](https://www.sec.gov/Archives/edgar/data/320187/000032018726000088/nke-20260531.htm)


## Q4: Summarise Under Armour's cybersecurity section from its fiscal 2026 10-K.

# Under Armour — Item 1C Cybersecurity, FY2026 10-K (year ended 2026-03-31)

Source: [ua-20260331.htm](https://www.sec.gov/Archives/edgar/data/1336917/000133691726000073/ua-20260331.htm) (Item 1C, ~813 words)

**Risk management and strategy**
- Cybersecurity is run as a dedicated program that is aligned to and informed by the company's global **enterprise risk management (ERM)** program, designed to detect, identify, classify and mitigate cyber and data-security threats. It factors in compliance requirements, risks to revenue channels, third-party engagement risk, consumer/employee data security and global enterprise security.
- **Independent third parties** conduct periodic, risk-based penetration testing and targeted security audits; a **third-party vendor provides 24/7 monitoring** of cybersecurity alerts.
- A **data incident response plan** defines procedures for responding to incidents, including when and how to escalate to executive leadership, the Board, other stakeholders and law enforcement.
- **Cyber liability insurance** is maintained, with the caveat that it may not cover all incident types or all losses.
- Controls on the people side: information security and privacy notices/policies reviewed and updated periodically; **annual cyber and data-privacy training** for all employees with corporate system access; annual **role-based PCI DSS training** on payment card data for relevant employees; **annual tabletop exercises** with senior management and **periodic phishing simulations**.
- **Third-party risk management program** covers vendors that run networks and systems outside Under Armour's direct control, with cybersecurity and data-privacy assessments at onboarding that classify risk by data type handled and the business impact of a significant disruption.

**Governance**
- The **Board has delegated primary oversight** of IT, cybersecurity and data-privacy risk to the **Audit Committee**, while retaining oversight of management's overall risk-management approach.

_(cut)_


## Q5: What are Tesla's biggest risks according to its annual report?

**Tesla isn't in this index**, so I can't answer that question from these filings.

The indexed 10-Ks cover ten companies, two fiscal years each:

| Sector | Companies |
|---|---|
| Tech | Apple (FY2025–26), Microsoft (FY2025–26) |
| Beverages | Coca-Cola (FY2024–25), PepsiCo (FY2024–25) |
| Retail | Walmart (FY2025–26), Target (FY2025–26) |
| Autos | **Ford (FY2024–25), General Motors (FY2024–25)** |
| Apparel | Nike (FY2025–26), Under Armour (FY2025–26) |

I ran the Tesla query anyway to be sure — it returned only Ford and GM passages, confirming no Tesla content is indexed. Searching without a company match silently falls back to the whole corpus, so a Tesla question here would quietly get answered from someone else's filing; not useful.

The closest substitute is the auto pair. For example, GM's FY2024 Item 1A leads with EV-adoption risk — that consumer uptake "has been slower than anticipated," which could force it to underutilize plants or cut production shifts, and that it "may be unable to successfully deliver on our EV strategy" ([gm-20241231.htm](https://www.sec.gov/Archives/edgar/data/1467858/000146785825000032/gm-20241231.htm)). That's the same EV-demand exposure Tesla would discuss, from a competitor's vantage point.

Want me to pull the full risk-factor picture for Ford and GM, or compare the two?

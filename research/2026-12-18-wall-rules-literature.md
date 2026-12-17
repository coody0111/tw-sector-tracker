# 圖牆規則文獻回顧（逆風大動能突破／Oliver Kell 10/20 EMA 週期）

- 日期：2026-12-18
- 用途：替「K 線圖牆」兩套規則（**逆風大**、**Kell**，各自獨立，不合併）回測前，整理相關學術文獻
- 範圍：只做文獻查核，**沒有跑任何回測**，也不代表任何規則「有效」
- 查核方式：以期刊頁、DOI、RePEc（EconPapers／IDEAS）書目頁、作者或研究中心公開的工作論文版本、學校論文系統為準。
  每一條都附查核網址。多數文章全文要付費，**「主要發現」大多只核對到摘要**；表格寫「摘要層級」就是只看過摘要。
  查不到的寫「未查到」，不補數字。

縮寫：JF＝Journal of Finance；RFS＝Review of Financial Studies；PBFJ＝Pacific-Basin Finance Journal；JEF＝Journal of Empirical Finance。

---

## 一、十篇指定文獻

### 1. Jegadeesh & Titman (1993)：動能

| 項目 | 內容 |
|---|---|
| 完整書目 | Jegadeesh, N., & Titman, S. (1993). Returns to Buying Winners and Selling Losers: Implications for Stock Market Efficiency. *JF*, 48(1), 65–91. DOI: 10.1111/j.1540-6261.1993.tb04702.x |
| 樣本與期間 | 美國股票。期間：二手來源寫 1965–1989（[UCLA Anderson Review](https://www.anderson-review.ucla.edu/momentum/)）；另一篇二手來源寫法不同。**原文期間本次未核到** |
| 方法 | 依過去 3～12 個月報酬排序，買進贏家、賣出輸家，持有 3～12 個月 |
| 主要發現（照摘要） | 買贏家賣輸家的策略，在 3～12 個月持有期有顯著正報酬；這些報酬看起來不是系統性風險造成的；形成後第一年的超額報酬，有一部分在接下來兩年消失（[EconPapers](https://econpapers.repec.org/RePEc:bla:jfinan:v:48:y:1993:i:1:p:65-91)） |
| 用在台股日資料的限制 | 月頻、橫斷面多空組合，跟「單檔日 K 進出場」是不同問題；台股文獻多數說傳統動能在台灣不明顯（見第三節） |
| 對應規則 | 逆風大：「買強勢股」的整體前提 |
| 核對結果 | 卷期頁、DOI 吻合（DOI 來源：[ScienceOpen](https://scienceopen.com/document/vid/353659c4-af84-46db-89ea-36dd2d4496eb)、[IDEAS](https://ideas.repec.org/a/bla/jfinan/v48y1993i1p65-91.html)）。樣本期間只有二手來源 |

### 2. George & Hwang (2004)：52 週高點與動能

| 項目 | 內容 |
|---|---|
| 完整書目 | George, T. J., & Hwang, C.-Y. (2004). The 52-Week High and Momentum Investing. *JF*, 59(5), 2145–2176. DOI: 10.1111/j.1540-6261.2004.00695.x |
| 樣本與期間 | 美國股票；**確切期間本次未查到** |
| 方法 | 以「現價／過去 52 週最高價」排序，比較其與個股、產業過去報酬的預測力 |
| 主要發現（摘要層級） | 52 週高點可以解釋動能投資的一大部分獲利；用 52 週高點預測的未來報酬，長期不會反轉（[SUFE 學術通訊摘錄](https://academicnewsletter.sufe.edu.cn/info/361244)） |
| 用在台股日資料的限制 | 是月頻橫斷面排序；逆風大的「創波段高／歷史新高」是事件觸發，跟「接近 52 週高的程度」定義不同 |
| 對應規則 | 逆風大：創波段高、歷史新高；Kell：底部突破（Base n' Break）接近前高的情境 |
| 核對結果 | 作者是 George **與** Hwang 兩人。卷期頁、DOI 吻合（搜尋結果多處一致）。**期刊頁本次沒有直接打開** |

### 3. Brock, Lakonishok & LeBaron (1992)：簡單技術交易法則

| 項目 | 內容 |
|---|---|
| 完整書目 | Brock, W., Lakonishok, J., & LeBaron, B. (1992). Simple Technical Trading Rules and the Stochastic Properties of Stock Returns. *JF*, 47(5), 1731–1764. DOI: 10.1111/j.1540-6261.1992.tb04681.x |
| 樣本與期間 | 道瓊指數（DJIA）日資料，1897–1986 |
| 方法 | 均線（moving average）與區間突破（trading range break）兩類共 26 條規則；用 bootstrap 跟隨機漫步、AR(1)、GARCH-M、EGARCH 等虛無模型比較 |
| 主要發現（照摘要） | 買進訊號後報酬高於賣出訊號，且波動較低；賣出訊號後報酬為負，現有均衡模型不易解釋（[IDEAS](https://ideas.repec.org/a/bla/jfinan/v47y1992i5p1731-64.html)、[EconPapers](https://econpapers.repec.org/RePEc:bla:jfinan:v:47:y:1992:i:5:p:1731-64)） |
| 用在台股日資料的限制 | 對象是**指數**不是個股；沒有扣交易成本；後來被 Sullivan 等（1999）證實樣本外不成立（見第 7 篇） |
| 對應規則 | 逆風大：MA5>MA10>MA20、平台／頸線突破（區間突破）；Kell：價格站回 10/20 EMA |
| 核對結果 | 吻合 |

### 4. Gervais, Kaniel & Mingelgrin (2001)：高成交量報酬溢酬

| 項目 | 內容 |
|---|---|
| 完整書目 | Gervais, S., Kaniel, R., & Mingelgrin, D. (2001). The High-Volume Return Premium. *JF*, 56(3), 877–919. DOI: 10.1111/0022-1082.00349 |
| 樣本與期間 | 工作論文版（1998-12-17 版）：CRSP 的 NYSE 股票，1963-08 至 1996-12，切成 161 段、每段 50 個交易日（[Wharton 工作論文 PDF](https://rodneywhitecenter.wharton.upenn.edu/wp-content/uploads/2014/04/9901.pdf)）。正式版是否相同**未核對** |
| 方法 | 形成期（1 天或 1 週）的成交量落在前 49 天參考期的最高（最低）10% 就分為高（低）量股，看之後 1、10、20 個交易日的報酬 |
| 主要發現（照摘要） | 一天到一週成交量異常高（低）的股票，接下來一個月傾向上漲（下跌）；報酬自我相關、公司公告、市場風險、流動性看起來無法解釋（[Duke Scholars](https://scholars.duke.edu/publication/773086)、[EconPapers](https://econpapers.repec.org/RePEc:bla:jfinan:v:56:y:2001:i:3:p:877-919)）。工作論文版還寫：量增**沒有**伴隨極端報酬時效果更強 |
| 用在台股日資料的限制 | 他們的「高量」是相對自身歷史的排名，而且效果在**不伴隨大漲**時更強；逆風大的「帶量長紅」剛好是量價同時極端，不能直接套用這篇的結論。台股方向不一致（見第三節） |
| 對應規則 | 逆風大：帶量長紅突破的「量倍數」；Kell：Bull Snort（量大上漲）、突破缺口 |
| 核對結果 | 吻合 |

### 5. Moskowitz & Grinblatt (1999)：產業動能

| 項目 | 內容 |
|---|---|
| 完整書目 | Moskowitz, T. J., & Grinblatt, M. (1999). Do Industries Explain Momentum? *JF*, 54(4), 1249–1290. DOI: 10.1111/0022-1082.00146 |
| 樣本與期間 | 美國股票；產業數與期間**本次未查到** |
| 方法 | 比較產業動能與個股動能策略 |
| 主要發現（照摘要） | 產業報酬有強而普遍的動能，可解釋個股動能的很大一部分；控制產業動能後，個股動能策略的獲利顯著降低；產業動能在控制規模、淨值市價比、個股動能、橫斷面離散度、微結構效應後仍存在（[EconPapers](https://econpapers.repec.org/RePEc:bla:jfinan:v:54:y:1999:i:4:p:1249-1290)、[AQR](https://www.aqr.com/insights/research/journal-article/do-industries-explain-momentum)） |
| 用在台股日資料的限制 | 美國產業分類跟本專案族群分類不同；持有期是 6～12 個月等中期 |
| 對應規則 | 逆風大：「集中在領漲族群最強的股票」；Kell：Top Dog 選股 |
| 核對結果 | 吻合 |

### 6. Lo, Mamaysky & Wang (2000)：技術分析的基礎（型態辨識）

| 項目 | 內容 |
|---|---|
| 完整書目 | Lo, A. W., Mamaysky, H., & Wang, J. (2000). Foundations of Technical Analysis: Computational Algorithms, Statistical Inference, and Empirical Implementation. *JF*, 55(4), 1705–1765. DOI: 10.1111/0022-1082.00265（工作論文版 NBER w7613） |
| 樣本與期間 | 大量美國股票，1962–1996（[作者頁摘要](https://web.mit.edu/Alo/www/Papers/techanal.html)） |
| 方法 | 用非參數核迴歸（kernel regression）自動辨識頭肩、雙底等型態，比較「出現型態後」與「無條件」的日報酬分配 |
| 主要發現（照摘要） | 數種技術指標確實提供額外資訊，可能有實用價值（[作者頁](https://web.mit.edu/Alo/www/Papers/techanal.html)、[NBER](https://www.nber.org/papers/w7613)） |
| 用在台股日資料的限制 | 證明的是「報酬分配有差異」，不是「扣成本後能賺錢」；交易所分組結果本次未核對 |
| 對應規則 | 兩套都有關：怎麼把「平台、頸線、楔形、內包線、影線」寫成可重現的程式定義 |
| 核對結果 | 吻合 |

### 7. Sullivan, Timmermann & White (1999)：資料窺探與 bootstrap（Reality Check）

| 項目 | 內容 |
|---|---|
| 完整書目 | Sullivan, R., Timmermann, A., & White, H. (1999). Data-Snooping, Technical Trading Rule Performance, and the Bootstrap. *JF*, 54(5), 1647–1691. DOI: 10.1111/0022-1082.00163 |
| 樣本與期間 | DJIA 日資料 1897–1996；樣本內 1897–1986（同 Brock 等），樣本外 1987-01 至 1996-12；S&P 500 期貨 1984-01 至 1996-12 |
| 方法 | 把 Brock 等的 26 條規則擴充成 7,846 組參數，用 White Reality Check bootstrap 在「全部規則」的範圍內校正資料窺探 |
| 主要發現（照原文） | 1897–1986 期間某些規則校正後仍勝過基準；但 1987–1996 樣本外，最佳規則沒有勝過基準的機率接近 12%，作者說這段期間「幾乎沒有證據」技術規則有經濟價值；S&P 500 期貨（1984 年起約 13 年）沒有證據勝過基準（[期刊版 PDF，教學用轉存](https://bashtage.github.io/kevinsheppard.com/files/teaching/mfe/advanced-econometrics/Sullivan_Timmermann_White.pdf)；書目見 [EconPapers](https://econpapers.repec.org/RePEc:bla:jfinan:v:54:y:1999:i:5:p:1647-1691)） |
| 用在台股日資料的限制 | 這篇本身就是方法論提醒：只有把「試過的所有參數組合」一起校正才算數 |
| 對應規則 | 兩套都有關：量倍數、黑 K 大小、平台寬度、乖離 % 這些待定參數一旦掃格點，就是這篇講的情境 |
| 核對結果 | 吻合 |

### 8. McLean & Pontiff (2016)：發表後衰退

| 項目 | 內容 |
|---|---|
| 完整書目 | McLean, R. D., & Pontiff, J. (2016). Does Academic Research Destroy Stock Return Predictability? *JF*, 71(1), 5–32. DOI: 10.1111/jofi.12365 |
| 樣本與期間 | 已發表的 97 個橫斷面報酬預測變數（美國）；期間本次未查到 |
| 方法 | 比較每個變數在原始樣本內、樣本外（發表前）、發表後的報酬 |
| 主要發現 | 組合報酬樣本外低 26%、發表後低 58%；差額約 32 個百分點作者歸因於投資人從論文學到錯價（[CFA Digest 摘要](https://rpc.cfainstitute.org/research/cfa-digest/2016/06/does-academic-research-destroy-stock-return-predictability-digest-summary)；書目 [EconPapers](https://econpapers.repec.org/RePEc:bla:jfinan:v:71:y:2016:i:1:p:5-32)） |
| 用在台股日資料的限制 | 是美國學術異常，不是技術型態；但「公開廣為流傳的規則會變弱」這點對 Kell（有付費課程）、逆風大（公開分享）都同樣適用 |
| 對應規則 | 兩套都有關：發表後衰退 |
| 核對結果 | 吻合。26%／58% 是 CFA Digest 對正式版的摘要，**期刊原文本次沒有直接打開** |

### 9. Chui, Titman & Wei (2010)：個人主義與全球動能

| 項目 | 內容 |
|---|---|
| 完整書目 | Chui, A. C. W., Titman, S., & Wei, K. C. J. (2010). Individualism and Momentum around the World. *JF*, 65(1), 361–392. DOI: 10.1111/j.1540-6261.2009.01532.x |
| 樣本與期間 | 41 國、2 萬多檔個股，1980–2003（[HKUST BizInsight](https://bm.hkust.edu.hk/bizinsight/2010/05/roll-cross-cultural-differences-momentum-profits)） |
| 方法 | 用 Hofstede 個人主義指數（跟過度自信、自我歸因偏誤有關）解釋各國動能獲利差異 |
| 主要發現（照摘要） | 個人主義跟成交量、波動、動能獲利大小正相關；控制分析師預測離散度、交易成本等變數後關係仍在（[IDEAS](https://ideas.repec.org/a/bla/jfinan/v65y2010i1p361-392.html)）。**關於亞洲**：動能在東亞明顯較弱；東亞國家個人主義分數低；把東亞國家排除後主要結論不變（[HKUST BizInsight](https://bm.hkust.edu.hk/bizinsight/2010/05/roll-cross-cultural-differences-momentum-profits)） |
| 用在台股日資料的限制 | **台灣的國別數字本次未查到**（摘要與二手介紹都沒有點名台灣）。只能說「東亞整體動能較弱」，不能說「論文證實台灣沒有動能」 |
| 對應規則 | 逆風大：買強勢股的前提在台灣可能較弱 |
| 核對結果 | 書目吻合；台灣細節未查到 |

### 10. Barber, Lee, Liu & Odean：台灣散戶與當沖客

實際找到的三篇（任務描述沒給篇名，以下是查到的）：

| 篇 | 完整書目 | 樣本 | 主要發現（摘要層級） | 來源 |
|---|---|---|---|---|
| 10a | Barber, B. M., Lee, Y.-T., Liu, Y.-J., & Odean, T. (2009). Just How Much Do Individual Investors Lose by Trading? *RFS*, 22(2), 609–632. DOI: 10.1093/rfs/hhn046 | 台灣證交所 1995–1999 全部投資人全部交易 | 散戶合計組合每年績效落後 3.8 個百分點；損失約當台灣 GDP 2.2%；幾乎全部損失來自積極（市價、主動成交）委託 | [EconPapers](https://econpapers.repec.org/RePEc:oup:rfinst:v:22:y:2009:i:2:p:609-632)、[作者 PDF](https://faculty.haas.berkeley.edu/odean/papers%20current%20versions/justhowmuchdoindividualinvestorslose_rfs_2009.pdf) |
| 10b | Barber, B. M., Lee, Y.-T., Liu, Y.-J., & Odean, T. (2014). The Cross-Section of Speculator Skill: Evidence from Day Trading. *Journal of Financial Markets*, 18, 1–24. DOI: 10.1016/j.finmar.2013.05.006 | 台灣當沖客 1992–2006 | 依前一年績效排序，排名前 500 的當沖客隔年有正報酬，排名後段為負；能穩定在扣費後賺到超額報酬的不到當沖客人數的 1% | [IDEAS](https://ideas.repec.org/a/eee/finmar/v18y2014icp1-24.html)、[eScholarship](https://escholarship.org/uc/item/7k75v0qx) |
| 10c | Barber, B. M., Lee, Y.-T., Liu, Y.-J., Odean, T., & Zhang, K. (2020). Learning, Fast or Slow. *Review of Asset Pricing Studies*, 10(1), 61–93（舊稿名 "Do Day Traders Rationally Learn About Their Ability?"） | 台灣 1992–2006 完整交易資料 | 理性學習模型無法解釋當沖投機行為；虧損的當沖客比較會退出 | [IDEAS](https://ideas.repec.org/a/oup/rasset/v10y2020i1p61-93..html) |

- 用在台股日資料的限制：這些是**投資人行為**研究，不檢驗任何技術型態。跟本專案的關係是：台股散戶比重高、短線交易大多虧錢，
  回測必須扣足交易成本（手續費＋證交稅），而且 10a 指出損失主要來自主動成交，代表「追價」本身就有成本。
- 對應規則：兩套都有關（交易成本、追價滑價假設）。
- 核對結果：10c 有第五作者 Ke Zhang，期刊是 *Review of Asset Pricing Studies*，不是四人合著的 RFS。

---

## 二、指定文獻核對摘要

| # | 指定描述 | 核對結果 |
|---|---|---|
| 1 | Jegadeesh & Titman 1993 | 吻合；樣本期間只查到二手來源 |
| 2 | George & Hwang 2004 | 吻合；樣本期間未查到 |
| 3 | Brock, Lakonishok & LeBaron 1992 | 吻合 |
| 4 | Gervais, Kaniel & Mingelgrin 2001 | 吻合；樣本細節取自 1998 工作論文版 |
| 5 | Moskowitz & Grinblatt 1999 | 吻合；產業數、期間未查到 |
| 6 | Lo, Mamaysky & Wang 2000 | 吻合 |
| 7 | Sullivan, Timmermann & White 1999 | 吻合（原文已核） |
| 8 | McLean & Pontiff 2016 | 吻合；數字取自 CFA Digest |
| 9 | Chui, Titman & Wei 2010 | 書目吻合；**論文對台灣的國別結果未查到** |
| 10 | Barber, Lee, Liu & Odean | 查到三篇（2009 RFS、2014 JFM、2020 RAPS）；2020 那篇是五位作者 |

---

## 三、台股（TWSE／TPEx）實證文獻

**重要提醒**：以下全部只核對到書目與摘要；多數樣本只有上市（TWSE），**沒有一篇確定涵蓋上櫃（TPEx）**。

### 3.1 動能（期刊）

| 書目 | 樣本 | 主要發現（摘要層級） | 對應 | 來源 |
|---|---|---|---|---|
| Hameed, A., & Kusnadi, Y. (2002). Momentum Strategies: Evidence from Pacific Basin Stock Markets. *Journal of Financial Research*, 25(3), 383–397. DOI: 10.1111/1475-6803.00025 | 6 個亞洲市場，1981–1994（**是否含台灣未查到**） | 不限制的動能策略沒有顯著獲利；國家中立策略的小幅報酬在控制規模與週轉率後消失 | 逆風大：動能前提 | [IDEAS](https://ideas.repec.org/a/bla/jfnres/v25y2002i3p383-397.html)、[SMU](https://ink.library.smu.edu.sg/soa_research/1154) |
| Du, D., Huang, Z., & Liao, B.-S. (2009). Why Is There No Momentum in the Taiwan Stock Market? *Journal of Economics and Business*, 61(2), 140–152. DOI：頁面未列（ScienceDirect 編號 S0148-6195(08)00032-5） | 台灣；期間頁面未列 | 台灣「空頭市場狀態」比美國更常出現，空頭後動能獲利更負；作者認為新興市場缺乏動能較可能來自狀態相依，而不是文化差異 | 逆風大：動能前提、大盤狀態 | [EconPapers](https://econpapers.repec.org/RePEc:eee:jebusi:v:61:y:2009:i:2:p:140-152) |
| Lin, C., Ko, K.-C., Feng, Z.-X., & Yang, N.-T. (2016). Market Dynamics and Momentum in the Taiwan Stock Market. *PBFJ*, 38, 59–75. DOI: 10.1016/j.pacfin.2016.03.009 | 台灣；期間頁面未列 | 摘要寫「既有文獻普遍發現台股沒有動能溢酬」；市場維持同一狀態時動能獲利顯著為正，狀態轉換時顯著反轉；正獲利集中在受關注度高的股票 | 逆風大：動能前提、大盤狀態 | [EconPapers](https://econpapers.repec.org/RePEc:eee:pacfin:v:38:y:2016:i:c:p:59-75) |
| Yang, N.-T., Chu, H.-H., Ko, K.-C., & Lee, S.-W. (2018). Continuing Overreaction and Momentum in a Market with Price Limits. *PBFJ*, 48, 56–71. DOI: 10.1016/j.pacfin.2018.01.005 | 台灣；期間頁面未列 | 傳統動能在台灣無效，但用「帶正負號的成交量」衡量的持續過度反應有強預測力：中期延續、長期反轉；漲跌停會抑制過度反應，用**非觸及漲跌停日**的量比較乾淨 | 逆風大：帶量突破、漲跌停處理 | [EconPapers](https://econpapers.repec.org/RePEc:eee:pacfin:v:48:y:2018:i:c:p:56-71) |
| Chen, H.-Y., Hsieh, C.-H., & Lee, C.-F. (2023). Revisiting the Momentum Effect in Taiwan: The Role of Persistency. *PBFJ*, 78, 101943. DOI: 10.1016/j.pacfin.2023.101943 | 台灣 | 贏家、輸家組合週轉率高，削弱動能獲利；改用「持續性」篩選的策略在中期有顯著獲利 | 逆風大：均線多頭排列（持續上漲）的概念 | [IDEAS](https://ideas.repec.org/a/eee/pacfin/v78y2023ics0927538x23000094.html) |

### 3.2 52 週高點（期刊＋碩士論文）

| 書目 | 樣本 | 主要發現（摘要層級） | 來源 |
|---|---|---|---|
| Hao, Y., Chu, H.-H., Ho, K.-Y., & Ko, K.-C. (2016). The 52-Week High and Momentum in the Taiwan Stock Market: Anchoring or Recency Biases? *International Review of Economics & Finance*, 43, 121–138. DOI: 10.1016/j.iref.2015.10.035 | 台灣 1982-01 至 2012-12 | 52 週高點策略獲利被 1 月負報酬削弱；綜合比較下 1982–2012 由 52 週高點策略主導動能報酬；作者結論是證據混合，錨定與近因偏誤並存 | [EconPapers](https://econpapers.repec.org/RePEc:eee:reveco:v:43:y:2016:i:c:p:121-138) |
| 【碩士論文】尤智加（2022）。52週高點與動能投資策略：隨機優越架構下之比較。國立臺灣大學財務金融學系碩士論文 | 上市公司 | 持有 6 個月時 52 週高點策略沒有顯著優於其他動能策略；持有 12 個月時呈「幾乎一階隨機優越」 | [NTU 論文系統](https://tdr.lib.ntu.edu.tw/handle/123456789/84014?mode=full) |

對應：逆風大「創波段高／歷史新高」。限制：都是月頻排序，不是日線突破事件。

### 3.3 均線／區間突破規則

| 書目 | 樣本 | 主要發現（摘要層級） | 來源 |
|---|---|---|---|
| Kung, J. J. (2009). Predictability of Technical Trading Rules: Evidence from the Taiwan Stock Market. *Review of Applied Economics*, 5(1–2)（起始頁 17；EconBiz 另有一筆 vol. 12、pp. 49–65 的紀錄，**卷期有出入，未釐清**） | 加權指數日收盤 1975–2007 | 早期子期間有預測力，1997–2007 減弱；作者歸因於 QFII 等開放改革 | [IDEAS](https://ideas.repec.org/a/ags/reapec/143216.html)、[EconBiz](https://www.econbiz.de/Record/predictability-of-technical-trading-rules-evidence-from-the-taiwan-stock-market-kung-james/10010911557) |
| Metghalchi, M., Du, J., & Ning, Y. (2009). Validation of Moving Average Trading Rules: Evidence from Hong Kong, Singapore, South Korea, Taiwan. *Multinational Business Review*, 17(3), 101–122. DOI: 10.1108/1525383X200900019 | 四市場指數；期間摘要未列 | 兩條均線規則有預測力、可勝過買進持有；台灣個別結果摘要未分列 | [Emerald](https://www.emerald.com/insight/content/doi/10.1108/1525383X200900019/full/html) |
| 【碩士論文】鄭永欣（2009）。技術交易法則是否能夠在台灣股票市場獲利？國立政治大學國際經營與貿易學系碩士論文 | 加權指數 1981–2008、產業指數 | 仿 Brock 等的均線、區間突破規則在台灣指數有預測力，扣交易成本後仍為正（未經同儕審查） | [政大論文系統](https://thesis.lib.nccu.edu.tw/detail/2f371c01206fe5cb6003d5cc21e5b315/) |

對應：逆風大 MA5>MA10>MA20、平台突破；Kell 10/20 EMA。限制：**全部是指數**，不是個股；Kung 指出近期預測力減弱，跟 Sullivan 等的樣本外結論方向一致。
本次**沒有**查到用台股個股做 Reality Check 或其他資料窺探校正的研究。

### 3.4 漲跌停（磁吸效應、觸及漲停後續走勢）

| 書目 | 樣本 | 主要發現（摘要層級） | 來源 |
|---|---|---|---|
| Huang, Y.-S. (1998). Stock Price Reaction to Daily Limit Moves: Evidence from the Taiwan Stock Exchange. *Journal of Business Finance & Accounting*, 25(3–4), 469–483. DOI: 10.1111/1468-5957.00198 | 上市全部公司 1971–1993 | 漲停、跌停後都有顯著價格**反轉**，規模效應無法解釋 | [IDEAS](https://ideas.repec.org/a/bla/jbfnac/v25y1998i3-4p469-483.html) |
| Cho, D. D., Russell, J., Tiao, G. C., & Tsay, R. (2003). The Magnet Effect of Price Limits: Evidence from High-Frequency Data on Taiwan Stock Exchange. *JEF*, 10(1–2), 133–168. DOI：EconPapers 未列（ScienceDirect 編號 S0927-5398(02)00024-5） | 證交所盤中資料 | 價格接近漲停上限時有加速往上限移動的傾向（跌停端證據較弱），控制動能後仍在 | [EconPapers](https://econpapers.repec.org/RePEc:eee:empfin:v:10:y:2003:i:1-2:p:133-168) |
| Hsieh, P.-H., Kim, Y. H., & Yang, J. J. (2009). The Magnet Effect of Price Limits: A Logit Approach. *JEF*, 16(5), 830–837 | 證交所成交資料 | 接近上（下）限時上漲（下跌）機率升高 | [EconPapers](https://econpapers.repec.org/RePEc:eee:empfin:v:16:y:2009:i:5:p:830-837) |
| Wong, W., Chang, M. C., & Tu, A. H. (2009). Are Magnet Effects Caused by Uninformed Traders? Evidence from Taiwan Stock Exchange. *PBFJ*, 17(1), 28–40 | 證交所成交與報價資料 | 磁吸效應主要來自無資訊散戶；法人主導時不顯著 | [EconPapers](https://econpapers.repec.org/RePEc:eee:pacfin:v:17:y:2009:i:1:p:28-40) |
| Chang & Chang (2021). The Magnet Effect Under Relaxed Daily Price Limits: Evidence From Taiwan. *International Journal of Business and Finance Research*, 15(1), 33–44 | 漲跌幅放寬前後 | 摘要細節本次未核 | [IDEAS](https://ideas.repec.org/a/ibf/ijbfre/v15y2021i1p33-44.html) |

對應：逆風大「帶量長紅」很多會是漲停或接近漲停；Kell 突破缺口。
限制：磁吸是**盤中**現象，本專案是日資料；Huang（1998）是舊制度（當時漲跌幅限制跟現在不同）下的反轉結果，跟 Yang 等（2018）的中期延續結果不能互相取代。
**漲停日的成交量會被限制扭曲**（Yang 等 2018 的說法），算「量倍數」時要另外處理漲停日。

### 3.5 成交量

| 書目 | 樣本 | 主要發現 | 來源 |
|---|---|---|---|
| 【碩士論文】Chen Ching-Hang（2010；中文姓名未查到）。High-Volume Return Premium: Evidence from the Taiwan Stock Exchange（NDLTD 編號 099KNU00304019） | 上市 | 搜尋摘要寫高量股之後報酬較高、低量股為負；**本次頁面連線逾時，原頁未打開，只能算線索** | [NDLTD 轉錄頁](https://openaccess.library.uitm.edu.my/Record/ndltd-TW-099KNU00304019) |

另外搜尋時看到一份淡江大學國科會計畫報告（1976–2001）說台股平均報酬跟成交量**負相關**，本次未打開原文，**不列為證據**，只記為「方向可能相反，要查」。
本次**沒有**查到專門研究台股「帶量突破平台」的同儕審查論文。

---

## 四、對本專案回測的意義

只講文獻直接支持的事，不代表任何規則有效。

1. **回測前先登記候選參數**（Sullivan 等 1999）：量倍數、長紅／長黑實體大小、平台寬度、乖離 % 每個先寫好少數候選值
   （例如各 3～4 個）與選擇理由，存進 repo 後才跑。最後報結果時，要報「試過幾組」，並對全部組合做多重比較校正
   （Reality Check 類 bootstrap，或至少用前後半樣本同號；專案既有的 `research.verdict.grade()` 也要附）。
   Brock 等 1992 樣本內好看的規則，在 Sullivan 等的樣本外（1987–1996）沒有證據勝過基準。
2. **預期台股動能效果較弱或不穩定**：Chui 等說東亞動能較弱；Du 等、Lin 等的摘要都說台股傳統動能不明顯，
   而且跟大盤狀態有關（空頭後更差、狀態轉換時反轉）。逆風大「買強勢股」在台股要依大盤狀態分組看，不能只看全期平均。
3. **均線規則的台股證據都是指數、而且較舊**：Kung（2009）說 1997 年以後預測力減弱。個股層級、近年資料的結果文獻沒有給答案，
   只能靠自己回測，並且做樣本外切分（時間上後段留著不看）。
4. **量的定義要小心**：Gervais 等的高量溢酬是「量相對自身歷史排名」，且不伴隨大漲時更強；逆風大是「量價齊揚」，
   文獻沒有直接支持。台股漲停日的量受限制，Yang 等建議用非觸及漲跌停日。
5. **漲跌停的兩種方向都有文獻**：Huang（1998）漲停後反轉、Yang 等（2018）延續。日資料回測要把「隔天漲停買不到」
   的成交可行性寫進模擬（漲停鎖死無法以收盤價買進），不然會高估。
6. **交易成本照實扣**：Barber 等指出台灣散戶損失主要來自主動成交的追價委託；突破策略本來就是追價，回測要扣手續費、證交稅並假設滑價。
7. **發表後衰退**（McLean & Pontiff 2016）：Kell 與逆風大都是公開流傳的方法，就算歷史回測有效果，未來效果可能較小。
8. **涵蓋缺口**：沒有查到上櫃（TPEx）、沒有查到 Kell 型態（楔形突破、EMA 回抽站回、內包線、影線、外側反轉）的學術檢驗。
   這些只能說「文獻未涵蓋」，不能說「文獻支持」或「文獻反對」。

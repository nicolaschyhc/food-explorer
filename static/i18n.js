/*
  多國語言：JS 裡的翻譯函式 t()。

  base.html 會先把目前語言的翻譯字典放進 window.I18N（中文原文 → 英文），
  這個檔案再提供 t("中文")：查得到就回傳翻譯，查不到就回傳中文原文。
  繁體中文模式時字典是空的，所以一律顯示原文。

  有變數的句子用 {名稱} 佔位符：
    t("{n} 間店", { n: 3 })   →  中文「3 間店」、英文「3 places」
  英文有分單複數的句子，n 是 1 時會用單數那句（「1 place」）

  base.html 用 defer 載入它，而且放在其他 JS 前面；defer 的檔案照順序執行，
  所以其他 JS 執行時一定已經有 t() 可以用。
*/
(function () {
  var dict = window.I18N || {};

  window.t = function (text, vars) {
    // 鑰匙可以寫成「評分|表單欄位」（同一個中文在不同地方意思不同時）；查不到就只顯示「|」前面的字
    var result = Object.prototype.hasOwnProperty.call(dict, text) ? dict[text] : text.split("|")[0];
    // 單複數：翻譯是 { one: "...", other: "..." } 時，依 vars.n 是不是 1 挑一句（例如 "1 pt"、"80 pts"）
    if (result && typeof result === "object") {
      result = vars && Number(vars.n) === 1 ? result.one : result.other;
    }
    if (!vars) return result;
    // 把 {名稱} 換成 vars 裡的值；vars 裡沒有的名稱就保留原樣
    return result.replace(/\{(\w+)\}/g, function (whole, name) {
      return Object.prototype.hasOwnProperty.call(vars, name) ? String(vars[name]) : whole;
    });
  };
})();

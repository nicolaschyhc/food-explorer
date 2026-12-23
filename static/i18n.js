/*
  多國語言：JS 裡的翻譯函式 t()。

  base.html 會先把目前語言的翻譯字典放進 window.I18N（中文原文 → 英文），
  這個檔案再提供 t("中文")：查得到就回傳翻譯，查不到就回傳中文原文。
  繁體中文模式時字典是空的，所以一律顯示原文。

  有變數的句子用 {名稱} 佔位符：
    t("{n} 間店", { n: 3 })   →  中文「3 間店」、英文「3 places」

  base.html 用 defer 載入它，而且放在其他 JS 前面；defer 的檔案照順序執行，
  所以其他 JS 執行時一定已經有 t() 可以用。
*/
(function () {
  var dict = window.I18N || {};

  window.t = function (text, vars) {
    var result = Object.prototype.hasOwnProperty.call(dict, text) ? dict[text] : text;
    if (!vars) return result;
    // 把 {名稱} 換成 vars 裡的值；vars 裡沒有的名稱就保留原樣
    return result.replace(/\{(\w+)\}/g, function (whole, name) {
      return Object.prototype.hasOwnProperty.call(vars, name) ? String(vars[name]) : whole;
    });
  };
})();

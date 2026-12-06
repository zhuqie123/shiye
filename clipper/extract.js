// This expression is shared by the extension and the local Chrome collector.
(() => {
  const host = location.hostname;
  const path = location.pathname;
  const text = el => el?.innerText?.trim() || "";
  const src = value => /^https?:\/\//.test(value || "");
  const images = root => Array.from(new Set(Array.from(root?.querySelectorAll("img") || [],
    img => img.dataset.original || img.currentSrc || img.src).filter(src)));
  const find = selector => document.querySelector(selector);
  const make = (platform, id, title, body, author, media) => ({
    platform, id, title, body, author, images: media, url: location.origin + path
  });
  if (host === "www.zhihu.com" || host === "zhuanlan.zhihu.com") {
    const answer = path.match(/^\/(?:question\/\d+\/)?answer\/(\d+)\/?$/);
    const article = path.match(/^\/p\/(\d+)\/?$/);
    const question = path.match(/^\/question\/(\d+)\/?$/);
    if (question) {
      const heading = find("main h1.QuestionHeader-title, main .QuestionHeader-title, h1.QuestionHeader-title");
      if (!text(heading)) return null;
      const detail = find("main .QuestionRichText, .QuestionHeader .QuestionRichText");
      const more = detail?.querySelector(".QuestionRichText-more");
      if (detail?.classList.contains("QuestionRichText--collapsed") || text(more).includes("显示全部")) {
        if (more && !more.dataset.shiyeExpanded && !find('[role="dialog"]')) {
          more.dataset.shiyeExpanded = "1";
          more.click();
        }
        return null;
      }
      const description = detail?.querySelector(".RichText") || detail;
      const result = make("zhihu",question[1],text(heading),text(description).replace(/\s*收起\s*[\u200b\s]*$/, "").trim(),"",images(description));
      result.kind = "question";
      return result;
    }
    if (!answer && !article) return null;
    const visible = el => el && el.getClientRects().length > 0 && getComputedStyle(el).visibility !== "hidden";
    function belongsToAnswer(el) {
      if (el.dataset.answerId === answer[1] ||
          /"itemId"\s*:\s*"?(\d+)"?\s*[,}]/.exec(el.dataset.zop || "")?.[1] === answer[1]) return true;
      return Array.from(el.querySelectorAll('link[itemprop="url"], meta[itemprop="url"]')).some(link => {
        try {
          const u = new URL(link.href || link.content, location.href);
          return u.hostname === host && u.pathname.replace(/\/$/, "").endsWith("/answer/" + answer[1]);
        } catch { return false; }
      });
    }
    const scope = answer ? Array.from(document.querySelectorAll(".AnswerItem")).find(
      el => visible(el) && belongsToAnswer(el)) : find("article.Post-Main, .Post-Main, article") || document;
    if (!scope) return null;
    const buttons = Array.from(scope.querySelectorAll("button,[role=button]")).filter(visible);
    const gated = scope.querySelectorAll(".RichContent-paywall, .PaidAnswer-mask, .PurchaseMask, [class*='Paywall']");
    if (Array.from(gated).some(visible) || buttons.some(el =>
      /^(登录后查看全文|登录后阅读全文|购买后查看|购买阅读全文|开通会员.*(阅读|查看))$/.test(text(el)))) return null;
    const expand = buttons.find(el => /^(展开阅读全文|阅读全文|显示全部|展开全文)[\s​]*$/.test(text(el)));
    if (expand) {
      if (!expand.dataset.shiyeExpanded) {
        expand.dataset.shiyeExpanded = "1";
        expand.click();
      }
      return null;
    }
    if (scope.querySelector(".RichContent.is-collapsed")) return null;
    const body = scope.querySelector(answer ? ".RichContent-inner .RichText, .RichContent-inner" : ".Post-RichText");
    if (!visible(body) || !text(body)) return null;
    const canonical = find('link[rel="canonical"]');
    if (article && canonical) {
      const other = new URL(canonical.href).pathname.match(/^\/p\/(\d+)/);
      if (other && other[1] !== article[1]) return null;
    }
    return make("zhihu", (answer || article)[1], text(find(".QuestionHeader-title, .Post-Title, h1")) || document.title,
      text(body), text(scope.querySelector(".AuthorInfo-name, [itemprop=author] [itemprop=name]")), images(body));
  }
  if (host.endsWith(".douyin.com")) {
    const match = path.match(/\/(video|note)\/(\d+)\/?$/);
    if (!match) return null;
    const detail = find('[data-e2e="detail-video-desc"]');
    const root = detail?.closest('[data-e2e="feed-active-video"]') || document;
    const cover = root.querySelector("video[poster]")?.poster || find('meta[property="og:image"]')?.content;
    const author = text(root.querySelector('[data-e2e="video-author-name"],[data-e2e="detail-video-nickname"]'));
    if (text(detail) && src(cover)) return make("douyin", match[2], text(detail), text(detail), author, [cover]);
  }
  if (host.endsWith(".xiaohongshu.com")) {
    const id = path.match(/\/(?:explore|item)\/([a-f0-9]+)\/?$/)?.[1];
    const root = find("#noteContainer");
    if (!id || !root) return null;
    const body = text(root.querySelector("#detail-desc, .note-content .desc"));
    const title = text(root.querySelector("#detail-title, .note-content .title"));
    const media = images(root.querySelector(".note-slider, .swiper"));
    if ((title || body) && media.length) return make("xiaohongshu", id, title, body,
      text(root.querySelector(".author-wrapper .username")), media);
  }
  if (host.endsWith(".bilibili.com")) {
    const id = path.match(/^\/video\/(BV\w+)\/?$/)?.[1];
    const title = text(find("h1.video-title"));
    const cover = find('meta[itemprop="image"],meta[property="og:image"]')?.content;
    if (id && title && cover) return make("bilibili", id, title, text(find("#v_desc")),
      text(find(".up-name")), [new URL(cover, location.href).href]);
  }
  if (!/(^|\.)(zhihu|douyin|xiaohongshu|bilibili)\.com$/.test(host) && /^https?:$/.test(location.protocol)) {
    const root = find("#js_content,article,[itemprop=articleBody],main");
    if (text(root)) return {...make("web", location.href, text(find("h1")) || document.title,
      text(root), "", images(root)), url: location.href};
  }
  return null;
})()

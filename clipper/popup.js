document.querySelector("#save").onclick = async () => {
  const message = document.querySelector("#message");
  try {
    const [tab] = await chrome.tabs.query({active: true, currentWindow: true});
    const read = async () => (await chrome.scripting.executeScript({
      target: {tabId: tab.id}, files: ["extract.js"]
    }))[0]?.result;
    let record = await read();
    const host = new URL(tab.url).hostname;
    if (!record && ["www.zhihu.com","zhuanlan.zhihu.com"].includes(host)) {
      message.textContent = "正在等待目标正文展开…";
      for (let attempt = 0; attempt < 6 && !record; attempt++) {
        await new Promise(resolve => setTimeout(resolve, 400));
        record = await read();
      }
    }
    if (!record && host==="www.zhihu.com") {
      const [snapshot]=await chrome.scripting.executeScript({target:{tabId:tab.id},func:()=>{
        if (!/^\/question\/\d+\/?$/.test(location.pathname)) return null;
        const title=document.querySelector("main .QuestionHeader-title")?.innerText?.trim();
        if (!title) return null;
        const url=location.origin+location.pathname;
        return {platform:"link",id:url,url,title,body:"",author:"",images:[],
          capture_error:"问题标题可读，补充说明尚未展开"};
      }});
      record=snapshot?.result;
    }
    if (!record) {
      message.textContent = "未读到完整内容。请打开具体作品，展开正文后重试。";
      return;
    }
    try {
      const reply = await fetch("http://127.0.0.1:8731/api/import", {
        method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify(record)
      });
      if (!reply.ok) throw Error((await reply.json()).error || "本地收藏库未接收");
      message.textContent = record.capture_error ? "已提交问题标题和链接，全文待补。" : "已存入本机收藏库。";
      return;
    } catch (error) {
      if (!(error instanceof TypeError)) throw error;
    }
    const url = "data:application/json;charset=utf-8," + encodeURIComponent(JSON.stringify(record, null, 2));
    await chrome.downloads.download({url, filename: "cubox/" + record.platform + "-" + (["web","link"].includes(record.platform) ? "article" : record.id) + ".json"});
    message.textContent = "本地库未连接，已下载 JSON，可稍后导入。";
  } catch (error) {
    message.textContent = error.message;
  }
};

"use strict";

(() => {
  const root = document.documentElement;
  const seen = root.classList.contains("seen");

  // 滚动显现：只处理首屏以下的块，首屏内的块始终可见，不会先闪一下再淡入；
  // 本会话再次访问（boot.js 已加 seen）时全部直接可见。
  const items = document.querySelectorAll("[data-reveal]");
  if (!seen && items.length && "IntersectionObserver" in window) {
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            observer.unobserve(entry.target);
          }
        });
      },
      { rootMargin: "0px 0px -8% 0px" },
    );
    const fold = window.innerHeight * 0.92;
    items.forEach((element) => {
      // 视口高度为 0（后台预渲染、个别内置浏览器）时没法判断是否在首屏：不隐藏，宁可少一次动画也不让内容消失
      if (!fold || element.getBoundingClientRect().top < fold) return;
      element.classList.add("is-pending");
      observer.observe(element);
    });
  }

  // 长文目录随滚动高亮当前章节
  const tocLinks = document.querySelectorAll(".toc a[href^='#']");
  if (tocLinks.length && "IntersectionObserver" in window && typeof document.getElementById === "function") {
    const byId = new Map();
    tocLinks.forEach((link) => {
      if (typeof link.getAttribute !== "function") return;
      const id = link.getAttribute("href").slice(1);
      const heading = document.getElementById(id);
      if (heading) byId.set(heading, link);
    });
    if (byId.size) {
      let current = null;
      const activate = (link) => {
        if (current === link) return;
        if (current) current.classList.remove("is-active");
        current = link;
        if (current) current.classList.add("is-active");
      };
      const tocObserver = new IntersectionObserver(
        (entries) => {
          const hit = entries.find((entry) => entry.isIntersecting);
          if (hit) activate(byId.get(hit.target));
        },
        { rootMargin: "-10% 0px -70% 0px" },
      );
      byId.forEach((_, heading) => tocObserver.observe(heading));
    }
  }

  // 代码块一键复制（仅渐进增强，不影响无 JS 阅读）
  const blocks = document.querySelectorAll(".prose pre");
  if (blocks.length && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    const isEn = (root.getAttribute("lang") || "").startsWith("en");
    const idle = isEn ? "Copy" : "复制";
    const done = isEn ? "Copied" : "已复制";
    blocks.forEach((pre) => {
      if (!pre || !pre.parentNode || typeof pre.parentNode.insertBefore !== "function") return;
      const wrap = document.createElement("div");
      wrap.className = "code-block";
      pre.parentNode.insertBefore(wrap, pre);
      wrap.append(pre);
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "code-copy";
      btn.textContent = idle;
      let resetTimer = 0;
      btn.addEventListener("click", () => {
        const code = pre.querySelector("code");
        const text = code ? code.textContent : pre.textContent;
        navigator.clipboard.writeText(text || "").then(() => {
          btn.textContent = done;
          clearTimeout(resetTimer);
          resetTimer = setTimeout(() => { btn.textContent = idle; }, 1800);
        }).catch(() => {});
      });
      wrap.append(btn);
    });
  }

  // 阅读进度条（文章页渐进增强，无 JS 不影响阅读）
  if (
    document.body &&
    document.body.classList &&
    document.body.classList.contains("is-post") &&
    typeof document.body.append === "function" &&
    typeof window.requestAnimationFrame === "function"
  ) {
    const bar = document.createElement("div");
    bar.className = "read-progress";
    bar.setAttribute("aria-hidden", "true");
    document.body.append(bar);
    let ticking = false;
    const syncProgress = () => {
      ticking = false;
      const max = Math.max(1, root.scrollHeight - window.innerHeight);
      const ratio = Math.min(1, Math.max(0, window.scrollY / max));
      bar.style.transform = `scaleX(${ratio.toFixed(4)})`;
    };
    const onScroll = () => {
      if (ticking) return;
      ticking = true;
      window.requestAnimationFrame(syncProgress);
    };
    syncProgress();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll, { passive: true });
  }

  // 意图预取：鼠标悬停约 65ms、手指按下或键盘聚焦到链接时，同源页面先预取，
  // 跨域的链接（各子站）先预连接；真正点下去时，Chrome/Edge 直接用这份缓存或已建好的连接。
  // 省流量模式、2G 和已处理过的地址跳过；同源 prefetch 最多 8 条；失败不影响正常跳转。
  const connection = navigator.connection || {};
  if (connection.saveData || /(^|-)2g$/.test(connection.effectiveType || "")) return;

  const here = new URL(location.href);
  here.hash = "";
  const hinted = new Set([here.href]);
  let prefetched = 0;
  const MAX_PREFETCH = 8;
  let timer = 0;

  const hint = (rel, href) => {
    const link = document.createElement("link");
    link.rel = rel;
    link.href = href;
    document.head.append(link);
  };

  const warm = (anchor) => {
    const url = new URL(anchor.getAttribute("href"), location.href);
    if (!/^https?:$/.test(url.protocol)) return;
    if (url.origin !== location.origin) {
      if (!hinted.has(url.origin)) {
        hinted.add(url.origin);
        hint("preconnect", url.origin);
      }
      return;
    }
    url.hash = "";
    if (prefetched >= MAX_PREFETCH || hinted.has(url.href) || anchor.hasAttribute("download") || anchor.getAttribute("target") === "_blank") return;
    hinted.add(url.href);
    prefetched += 1;
    hint("prefetch", url.href);
  };

  const anchorOf = (event) => (event.target instanceof Element ? event.target.closest("a[href]") : null);

  document.addEventListener(
    "mouseover",
    (event) => {
      const anchor = anchorOf(event);
      clearTimeout(timer);
      if (anchor) timer = setTimeout(() => warm(anchor), 65);
    },
    { passive: true },
  );
  document.addEventListener(
    "touchstart",
    (event) => {
      const anchor = anchorOf(event);
      if (anchor) warm(anchor);
    },
    { passive: true },
  );
  document.addEventListener("focusin", (event) => {
    const anchor = anchorOf(event);
    if (anchor) warm(anchor);
  });
})();

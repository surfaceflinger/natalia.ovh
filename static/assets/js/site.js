if (!document.querySelectorAll) {
	// Legacy DOM without querySelectorAll, DOM creation, or addEventListener (e.g. PSP NetFront).
	var imgs = document.getElementsByTagName("img");
	for (var j = 0; j < imgs.length; j++) {
		if (imgs[j].id === "footer-bow") imgs[j].src = "/assets/img/bow.png";
	}
	var links = document.getElementsByTagName("a");
	for (var k = 0; k < links.length; k++) {
		if ((" " + links[k].className + " ").indexOf(" addr ") === -1) continue;
		links[k].onclick = function () {
			var href = this.getAttribute("href") || "";
			window.prompt("Address", href.slice(href.indexOf(":") + 1));
			return false;
		};
	}
} else {
	var rows = document.querySelectorAll(".tips .addr-row");
	var live = document.getElementById("copy-status");
	var liveTimer;

	var announceCopied = function (label) {
		// Clearing then re-setting after 50ms makes screen readers re-announce repeated clicks on the same row.
		live.textContent = "";
		clearTimeout(liveTimer);
		liveTimer = setTimeout(function () {
			live.textContent = label.replace(/^Copy /, "Copied ");
		}, 50);
	};

	var attachCopyButton = function (row) {
		var label = row.getAttribute("data-label");
		var address = row.getAttribute("data-copy");
		var link = row.getElementsByTagName("a")[0];
		var button = document.createElement("button");
		button.type = "button";
		button.className = "copy-addr";
		button.title = label;
		button.setAttribute("aria-label", label);
		row.insertBefore(button, link);
		if (link.hasAttribute("data-hide")) {
			link.setAttribute("aria-hidden", "true");
			link.setAttribute("tabindex", "-1");
		}
		var timer;

		var onCopied = function () {
			button.classList.add("copied");
			clearTimeout(timer);
			timer = setTimeout(function () {
				button.classList.remove("copied");
			}, 1400);
			announceCopied(label);
		};

		var legacyCopy = function () {
			var prevFocus = document.activeElement;
			var field = document.createElement("textarea");
			field.value = address;
			field.readOnly = true;
			field.style.cssText = "position:fixed;top:-9999px;left:-9999px;opacity:0;";
			document.body.appendChild(field);
			field.select();
			var ok = false;
			try {
				ok = document.execCommand("copy");
			} catch (e) {}
			document.body.removeChild(field);
			if (prevFocus && prevFocus.focus) prevFocus.focus();
			if (ok) return onCopied();
			window.prompt("Copy address:", address);
		};

		button.onclick = function () {
			var clipboard = navigator.clipboard;
			if (!clipboard || !clipboard.writeText) return legacyCopy();
			clipboard.writeText(address).then(onCopied, legacyCopy);
		};
	};

	for (var i = 0; i < rows.length; i++) {
		attachCopyButton(rows[i]);
	}
}

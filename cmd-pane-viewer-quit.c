/* Attribute application quit requests to a specific interactive viewer. */
#include <sys/types.h>

#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "tmux.h"

static enum cmd_retval cmd_pane_viewer_quit_exec(struct cmd *,
	    struct cmdq_item *);

const struct cmd_entry cmd_pane_viewer_quit_entry = {
	.name = "pane-viewer-quit",
	.args = { "rt:", 2, 3, NULL },
	.usage = "[-r] " CMD_TARGET_PANE_USAGE " cookie pid | cookie session-id viewer-id",
	.target = { 't', CMD_FIND_PANE, 0 },
	.exec = cmd_pane_viewer_quit_exec
};

static int
pane_viewer_is_attached(struct client *c, struct window_pane *wp)
{
	return (c->session != NULL &&
	    (c->flags & (CLIENT_CONTROL|CLIENT_NODETACHFLAGS)) == 0 &&
	    session_has(c->session, wp->window));
}

int
pane_viewer_quit_key(struct window_pane *wp, struct client *c,
    struct session *s, key_code key)
{
	char frame[128], kind;
	int len;

	if (wp->viewer_quit_cookie[0] == '\0' || c == NULL || s == NULL ||
	    c->session != s || !pane_viewer_is_attached(c, wp) ||
	    !(wp->screen->mode & MODE_BRACKETPASTE) || (key & KEYC_LITERAL))
		return (0);
	key &= ~KEYC_MASK_FLAGS;
	if (key == '\r' || key == KEYC_KP_ENTER)
		kind = 'e';
	else if (key == ('c'|KEYC_CTRL) || key == '\003')
		kind = 'c';
	else
		return (0);
	if (tcgetpgrp(wp->fd) != wp->pid ||
	    options_get_number(wp->options, "synchronize-panes"))
		return (0);

	/* Use one input event so another viewer's key cannot consume its origin. */
	len = xsnprintf(frame, sizeof frame, "\033[200~tmux-quit:%s:%u:%llu:%c\033[201~",
	    wp->viewer_quit_cookie, s->id, c->viewer_id, kind);
	bufferevent_write(wp->event, frame, len);
	return (1);
}

static enum cmd_retval
cmd_pane_viewer_quit_exec(struct cmd *self, struct cmdq_item *item)
{
	struct args		*args = cmd_get_args(self);
	struct window_pane	*wp = cmdq_get_target(item)->wp;
	struct client		*c, *origin = NULL;
	const char		*cookie = args_string(args, 0), *err;
	unsigned long long	 viewer_id;
	u_int			 session_id, count = 0;
	pid_t			 pid;

	if (wp->fd == -1 || wp->pid <= 0 || tcgetpgrp(wp->fd) != wp->pid) {
		cmdq_error(item, "pane application is not in the foreground");
		return (CMD_RETURN_ERROR);
	}
	if (args_has(args, 'r')) {
		pid = strtonum(args_string(args, 1), 1, INT_MAX, &err);
		if (args_count(args) != 2 || err != NULL || pid != wp->pid ||
		    strlen(cookie) != sizeof wp->viewer_quit_cookie - 1 ||
		    strspn(cookie, "0123456789abcdef") != strlen(cookie)) {
			cmdq_error(item, "invalid pane viewer quit registration");
			return (CMD_RETURN_ERROR);
		}
		strlcpy(wp->viewer_quit_cookie, cookie, sizeof wp->viewer_quit_cookie);
		cmdq_print(item, "ready");
		return (CMD_RETURN_NORMAL);
	}
	if (args_count(args) != 3 || *cookie == '\0' ||
	    strcmp(cookie, wp->viewer_quit_cookie) != 0)
		goto invalid;
	session_id = strtonum(args_string(args, 1), 0, UINT_MAX, &err);
	if (err != NULL)
		goto invalid;
	viewer_id = strtonum(args_string(args, 2), 1, LLONG_MAX, &err);
	if (err != NULL)
		goto invalid;
	TAILQ_FOREACH(c, &clients, entry) {
		if (!pane_viewer_is_attached(c, wp))
			continue;
		count++;
		if (c->session->id == session_id && c->viewer_id == viewer_id &&
		    !(c->flags & CLIENT_READONLY))
			origin = c;
	}
	if (origin == NULL)
		goto invalid;
	if (count > 1) {
		server_client_detach(origin, MSG_DETACH);
		cmdq_print(item, "detached");
	} else
		cmdq_print(item, "last");
	return (CMD_RETURN_NORMAL);

invalid:
	cmdq_error(item, "quit request has no matching attached viewer");
	return (CMD_RETURN_ERROR);
}

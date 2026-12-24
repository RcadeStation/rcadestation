/* RcadeStation LAN Play for the PS2's network adapter (DEV9): every Ethernet frame the PS2
 * sends goes to the desktop app on a loopback UDP socket, and the app's frames come back the
 * same way. The app carries them through the lobby to everyone else's PS2 (desktop xlink.rs),
 * as if all the consoles were on one switch: the games' LAN modes find each other by
 * broadcast. RCADE_PS2_LAN = "<our 127.0.0.1:port>|<the app's 127.0.0.1:port>".
 *
 * Each PS2 gets a random MAC and its own address on 10.77.0.0/24 from the core's internal
 * DHCP server (answered here, never sent to the others), so the games tell them apart. */
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <time.h>
#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
typedef SOCKET rc_sock;
#define RC_BAD INVALID_SOCKET
#define rc_close closesocket
#else
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <poll.h>
#include <unistd.h>
#include <fcntl.h>
typedef int rc_sock;
#define RC_BAD (-1)
#define rc_close close
#endif
#include "net.h"

typedef struct
{
	netif base;
	rc_sock fd;
	struct sockaddr_in app;
#ifdef _WIN32
	bool wsa;
#endif
} rcade_adapter;

static bool parse_addr(const char* s, size_t n, struct sockaddr_in* out)
{
	char buf[64];
	const char* colon;
	if (n == 0 || n >= sizeof(buf))
		return false;
	memcpy(buf, s, n);
	buf[n] = 0;
	colon = strrchr(buf, ':');
	if (!colon)
		return false;
	buf[colon - buf] = 0;
	memset(out, 0, sizeof(*out));
	out->sin_family = AF_INET;
	out->sin_port = htons((unsigned short)atoi(colon + 1));
	return inet_pton(AF_INET, buf, &out->sin_addr) == 1;
}

static bool rcade_recv(netif* n, NetPacket* pkt)
{
	rcade_adapter* a = (rcade_adapter*)n;
	int got;
	if (netif_internal_recv(n, pkt))
		return true;
	got = (int)recv(a->fd, pkt->buffer, (int)sizeof(pkt->buffer), 0);
	if (got <= 0)
		return false;
	return netif_verify(n, pkt, got);
}

static void rcade_wait_recv(netif* n)
{
	rcade_adapter* a = (rcade_adapter*)n;
#ifdef _WIN32
	fd_set r;
	struct timeval tv = {0, 20000};
	FD_ZERO(&r);
	FD_SET(a->fd, &r);
	select(0, &r, NULL, NULL, &tv);
#else
	struct pollfd p = {a->fd, POLLIN, 0};
	poll(&p, 1, 20);
#endif
}

static bool rcade_send(netif* n, NetPacket* pkt)
{
	rcade_adapter* a = (rcade_adapter*)n;
	netif_inspect_send(n, pkt);
	/* (DHCP and the internal DNS are this PS2's own) */
	if (netif_internal_send(n, pkt))
		return true;
	return sendto(a->fd, pkt->buffer, pkt->size, 0, (struct sockaddr*)&a->app, sizeof(a->app)) == pkt->size;
}

static void rcade_reset(netif* n) { (void)n; }
static void rcade_reload(netif* n) { (void)n; }
static void rcade_close(netif* n) { (void)n; }

static void rcade_destroy(netif* n)
{
	rcade_adapter* a = (rcade_adapter*)n;
	if (a->fd != RC_BAD)
		rc_close(a->fd);
#ifdef _WIN32
	if (a->wsa)
		WSACleanup();
#endif
	netif_deinit(n);
	free(a);
}

static const netif_ops rcade_ops = {
	rcade_recv, rcade_wait_recv, NULL, rcade_send,
	rcade_reset, rcade_reload, rcade_close, rcade_destroy};

netif* net_rcade_new(const char* spec)
{
	rcade_adapter* a = (rcade_adapter*)calloc(1, sizeof(*a));
	const char* bar = strchr(spec, '|');
	struct sockaddr_in me;
	u8 mac[6], ip[4] = {10, 77, 0, 0}, mask[4] = {255, 255, 255, 0}, gw[4] = {10, 77, 0, 1};
	unsigned r;
	if (!a)
		return NULL;
	netif_init(&a->base, &rcade_ops);
	a->fd = RC_BAD;
#ifdef _WIN32
	{
		WSADATA wsa;
		if (WSAStartup(MAKEWORD(2, 2), &wsa) == 0)
			a->wsa = true;
	}
#endif
	if (!bar || !parse_addr(spec, (size_t)(bar - spec), &me) || !parse_addr(bar + 1, strlen(bar + 1), &a->app))
	{
		log_cb(RETRO_LOG_ERROR, "DEV9: LAN Play: bad RCADE_PS2_LAN \"%s\"\n", spec);
		rcade_destroy(&a->base);
		return NULL;
	}
	a->fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
	if (a->fd == RC_BAD || bind(a->fd, (struct sockaddr*)&me, sizeof(me)) != 0)
	{
		log_cb(RETRO_LOG_ERROR, "DEV9: LAN Play: couldn't open the link port\n");
		rcade_destroy(&a->base);
		return NULL;
	}
#ifdef _WIN32
	{
		u_long on = 1;
		ioctlsocket(a->fd, FIONBIO, &on);
	}
#else
	fcntl(a->fd, F_SETFL, fcntl(a->fd, F_GETFL, 0) | O_NONBLOCK);
#endif
	/* (a random MAC and address: Sony's OUI, as every PS2 adapter has) */
	srand((unsigned)time(NULL) ^ (unsigned)(size_t)a ^ (unsigned)ntohs(me.sin_port) * 2654435761u);
	r = (unsigned)rand() ^ ((unsigned)rand() << 15);
	memcpy(mac, net_default_mac, 6);
	mac[3] = (u8)(r >> 16);
	mac[4] = (u8)(r >> 8);
	mac[5] = (u8)r;
	netif_set_mac(&a->base, mac);
	ip[3] = (u8)(20 + (r % 220));
	netif_init_servers(&a->base, NULL, true, ip, mask, gw);
	log_cb(RETRO_LOG_INFO, "DEV9: LAN Play: %02x:%02x:%02x:%02x:%02x:%02x at 10.77.0.%u\n",
		mac[0], mac[1], mac[2], mac[3], mac[4], mac[5], ip[3]);
	return &a->base;
}

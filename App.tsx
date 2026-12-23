import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator, Animated, AppState, Image, Modal, PanResponder, Platform, Pressable,
  ScrollView, StatusBar, StyleSheet, Text, TextInput, useWindowDimensions, View,
} from 'react-native';
import { SafeAreaProvider, SafeAreaView, useSafeAreaInsets } from 'react-native-safe-area-context';
import { LinearGradient } from 'expo-linear-gradient';
import createIconSet from '@expo/vector-icons/createIconSet';
import FeatherGlyphs from '@expo/vector-icons/build/vendor/react-native-vector-icons/glyphmaps/Feather.json';
import { AccessError, Action, apiForUser, Movie, MovieSearch, poster, Preferences, State, VodMarket, WatchlistActivity } from './src/api';
import { buildWatchlists, ListFilter, WatchlistEntry, Watchlists } from './src/watchlist';
import { detailMeta, movieDescription, movieOrigins, movieTitles, ratingText, seriesCounts } from './src/movieDisplay';
import type { Session } from '@supabase/auth-js';
import { authClient, authConfigured, restoreSignIn, signInWithGoogle, signOut } from './src/auth';

const C = { bg: '#101113', panel: '#191a1e', line: '#2a2b30', text: '#f4f2ed', muted: '#929297', accent: '#d9fb78', pink: '#f39ba8' };
declare function require(path: string): number;
// Keep the font in a public asset path: hardened static servers reject .pnpm paths.
const Feather = createIconSet(FeatherGlyphs, 'FrameFeather', require('./assets/Feather.ttf'));
type IconName = React.ComponentProps<typeof Feather>['name'];
type Tab = 'discover' | 'watchlist' | 'taste';
type SearchDeck = { query: string; result?: MovieSearch; error?: string };
const mobileWidth = 720;
const mobileHeaderHeight = 60;

function movieMeta(movie: Movie, withRuntime = false) {
  const runtime = withRuntime && movie.runtime ? `${Math.floor(movie.runtime / 60)}h ${movie.runtime % 60}m` : null;
  if (movie.series) {
    const duration = withRuntime && movie.runtime ? `${movie.runtime} min / ep` : null;
    return ['TV', movie.year, duration, movie.genres[0]].filter(Boolean).join('   ·   ');
  }
  return [movie.year, runtime, movie.genres.slice(0, withRuntime ? 2 : 1).join(' / ')].filter(Boolean).join('   ·   ');
}

function MovieTitles({ movie, variant, mobile }: {
  movie: Movie; variant: 'discover' | 'saved' | 'detail'; mobile?: boolean;
}) {
  const { primary, secondary } = movieTitles(movie);
  const long = primary.length > 25;
  const style = variant === 'saved' ? s.savedTitle : variant === 'detail' ? s.detailTitle : [
    s.movieTitle, long && { fontSize: 30 }, mobile && s.mobileMovieTitle,
    mobile && long && { fontSize: 22, lineHeight: 25 },
  ];
  return <>
    <Text numberOfLines={variant === 'saved' ? 2 : mobile ? 3 : undefined} style={style}>{primary}</Text>
    {!!secondary && <Text numberOfLines={variant === 'detail' ? undefined : 2}
      style={variant === 'saved' ? s.savedSubtitle : s.heroSubtitle}>{secondary}</Text>}
  </>;
}

const accessLabels = {
  flatrate: 'Subscription', free: 'Free', ads: 'With ads', rent: 'Rent', buy: 'Buy',
};

function VodProvider({ provider }: { provider: VodMarket['providers'][number] }) {
  const [failed, setFailed] = useState(false);
  const access = provider.access_types.map(type => accessLabels[type]).join(' · ');
  return <View style={s.vodProvider} accessible accessibilityLabel={`${provider.name}, ${access}`}>
    {provider.logo_path && !failed
      ? <Image source={{ uri: `https://image.tmdb.org/t/p/w154${provider.logo_path}` }}
          style={s.vodLogo} resizeMode="contain" accessibilityLabel={provider.name} onError={() => setFailed(true)} />
      : <View style={[s.vodLogo, s.vodFallback]}>
          <Text style={s.vodCaption} numberOfLines={3}>{provider.name}</Text>
        </View>}
    <Text style={s.vodCaption}>{access}</Text>
  </View>;
}

function SeriesInfo({ series }: { series: NonNullable<Movie['series']> }) {
  const [expanded, setExpanded] = useState(false);
  const hasSeasons = series.seasons.length > 0;
  return <>
    <Text style={s.detailLabel}>TV SERIES</Text>
    <Text style={s.detailValue}>{[series.type, series.status].filter(Boolean).join(' · ')}</Text>
    <Pressable disabled={!hasSeasons} accessibilityRole={hasSeasons ? 'button' : undefined}
      accessibilityState={hasSeasons ? { expanded } : undefined}
      onPress={() => setExpanded(value => !value)} style={s.seasonsToggle}>
      <View style={{ flex: 1 }}>
        <Text style={s.detailValue}>{seriesCounts(series)}</Text>
        <Text style={s.smallMuted}>Last aired · {series.last_air_date || 'Unknown'}</Text>
      </View>
      {hasSeasons && <Icon name={expanded ? 'chevron-up' : 'chevron-down'} color={C.accent} />}
    </Pressable>
    {expanded && series.seasons.map(season => <View key={season.id} style={s.seasonRow}>
      <Text style={s.detailValue}>{season.name || (season.season_number ? `Season ${season.season_number}` : 'Specials')}</Text>
      <Text style={s.smallMuted}>{season.episode_count} {season.episode_count === 1 ? 'episode' : 'episodes'} · {season.air_date || 'Date unknown'}</Text>
    </View>)}
    {!!series.creators?.length && <>
      <Text style={s.detailLabel}>CREATED BY</Text>
      <Text style={s.detailValue}>{series.creators.join(', ')}</Text>
    </>}
  </>;
}

function MovieInfo({ movie }: { movie: Movie }) {
  const { overview } = movieDescription(movie);
  const origins = movieOrigins(movie);
  const market = movie.vod?.PL;
  return <>
    <View style={s.chips}>{movie.genres.map(g => <Chip key={g} text={g} />)}</View>
    {!!overview && <Text style={s.overview}>{overview}</Text>}
    {movie.series && <SeriesInfo key={movie.id} series={movie.series} />}
    {!!movie.director && <><Text style={s.detailLabel}>DIRECTOR</Text><Text style={s.detailValue}>{movie.director}</Text></>}
    {!!movie.cast && <><Text style={s.detailLabel}>STARRING</Text><Text style={s.detailValue}>{movie.cast}</Text></>}
    {!!origins && <>
      <Text style={s.detailLabel}>{movie.origin_countries?.length === 1 ? 'COUNTRY OF ORIGIN' : 'COUNTRIES OF ORIGIN'}</Text>
      <Text style={s.detailValue}>{origins}</Text>
    </>}
    <Text style={s.detailLabel}>VOD IN POLAND</Text>
    {!market ? <Text style={s.detailValue}>Availability unknown</Text>
      : !market.providers.length ? <Text style={s.detailValue}>No offers listed</Text>
      : <View style={s.vodGrid}>
          {market.providers.map(provider => <VodProvider key={provider.id} provider={provider} />)}
        </View>}
    {market && <Text style={s.smallMuted}>Source: {market.source}</Text>}
  </>;
}
function Icon({ name, size = 20, color = C.muted }: { name: IconName; size?: number; color?: string }) { return <Feather name={name} size={size} color={color} />; }
function Button({ label, onPress, icon, primary = false, disabled = false, small = false, fill, style }: {
  label: string; onPress: () => void; icon?: IconName; primary?: boolean; disabled?: boolean; small?: boolean;
  fill?: string; style?: React.ComponentProps<typeof View>['style'];
}) {
  const background = fill ?? (primary ? C.accent : undefined);
  const color = background ? C.bg : C.text;
  return <Pressable accessibilityRole="button" accessibilityLabel={label} disabled={disabled} onPress={onPress}
    style={({ pressed }) => [s.button, background && { backgroundColor: background, borderColor: background }, small && { paddingVertical: 10 }, style, pressed && { opacity: .8 }, disabled && { opacity: .35 }]}>
    {icon && <Icon name={icon} size={16} color={color} />}<Text style={[s.buttonText, { color }]}>{label}</Text>
  </Pressable>;
}
function IconButton({ label, icon, onPress, disabled = false }: { label: string; icon: IconName; onPress: () => void; disabled?: boolean }) {
  return <Pressable accessibilityRole="button" accessibilityLabel={label} disabled={disabled} onPress={onPress}
    style={({ pressed }) => [s.button, s.iconButton, pressed && { opacity: .8 }, disabled && { opacity: .35 }]}>
    <Icon name={icon} size={19} color={C.text} />
  </Pressable>;
}
function Chip({ text, selected = false, onPress }: { text: string; selected?: boolean; onPress?: () => void }) {
  return <Pressable accessibilityRole={onPress ? 'button' : 'text'} accessibilityState={{ selected }} onPress={onPress} style={[s.chip, selected && s.chipSelected]}><Text style={[s.chipText, selected && { color: C.accent }]}>{text}</Text>{selected && onPress && <Icon name="check" size={12} color={C.accent} />}</Pressable>;
}
function Artwork({ movie, style, backdrop = false }: { movie: Movie; backdrop?: boolean; style?: React.ComponentProps<typeof View>['style'] }) {
  const [failed, setFailed] = useState(false);
  return <View style={[{ backgroundColor: movie.color, overflow: 'hidden' }, style]}>
    {movie.poster && !failed ? <Image source={{ uri: poster(movie) }} style={StyleSheet.absoluteFill} resizeMode="cover" onError={() => setFailed(true)} /> : !backdrop && <View style={s.artFallback}>
      <Icon name="film" size={34} color="#ffffff99" />
      <Text numberOfLines={3} style={s.fallbackTitle}>{movieTitles(movie).primary}</Text>
    </View>}
  </View>;
}

export default function App() { return <SafeAreaProvider><AuthGate /></SafeAreaProvider>; }

function AuthGate() {
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(authConfigured);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    if (!authConfigured) return;
    let active = true;
    let cleanup: (() => void) | undefined;
    try {
      const auth = authClient();
      const subscription = auth.onAuthStateChange((_event, next) => { if (active) setSession(next); });
      const onAppState = (status: string) => {
        if (status === 'active') void auth.startAutoRefresh();
        else void auth.stopAutoRefresh();
      };
      const listener = Platform.OS === 'web' ? undefined : AppState.addEventListener('change', onAppState);
      if (listener) onAppState(AppState.currentState);
      cleanup = () => { subscription.data.subscription.unsubscribe(); listener?.remove(); };
      void restoreSignIn().catch(e => { if (active) setError(e.message); })
        .finally(() => { if (active) setLoading(false); });
    } catch (e) { setError((e as Error).message); setLoading(false); }
    return () => { active = false; cleanup?.(); };
  }, []);
  const login = async () => {
    setError(''); setBusy(true);
    try { await signInWithGoogle(); } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  if (!loading && session) return <Frame key={session.user.id} userId={session.user.id} email={session.user.email} />;
  return <SafeAreaView style={s.root}><View style={[s.center, { padding: 24 }]}>
    <View style={s.row}>
      <View style={s.brandMark}><Icon name="aperture" color={C.bg} size={25} /></View>
      <Text style={s.brandText}>MoWe<Text style={{ color: C.accent }}>.</Text></Text>
    </View>
    {loading ? <ActivityIndicator accessibilityLabel="Checking sign-in" color={C.accent} /> : <>
      {!!error && <Text accessibilityRole="alert" style={[s.smallMuted, { color: C.pink, textAlign: 'center' }]}>{error}</Text>}
      <View>
        <Button primary label="Continue with Google" onPress={() => void login()} disabled={busy} />
      </View>
    </>}
  </View></SafeAreaView>;
}

function useOtherWatchlists(enabled: boolean, load: () => Promise<WatchlistActivity>, onAccessError: (e: AccessError) => void) {
  const [activity, setActivity] = useState<WatchlistActivity | null>(null);
  const [status, setStatus] = useState<'loading' | 'ready' | 'failed'>('loading');
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    setStatus('loading');
    if (!enabled) {
      setActivity(null);
      return;
    }
    let active = true;
    void load().then(result => {
      if (!active) return;
      setActivity(result);
      setStatus('ready');
    }).catch(e => {
      if (!active) return;
      setActivity(null);
      if (e instanceof AccessError) onAccessError(e);
      else setStatus('failed');
    });
    return () => { active = false; };
  }, [enabled, load, onAccessError, revision]);
  return { activity, loading: status === 'loading', failed: status === 'failed', reload: () => setRevision(value => value + 1) };
}

function Frame({ userId, email }: { userId: string; email?: string }) {
  const api = useMemo(() => apiForUser(userId), [userId]);
  const { width, height } = useWindowDimensions();
  const insets = useSafeAreaInsets();
  const desktop = width >= 1050;
  const mobile = width < mobileWidth;
  const mobileDeckHeight = Math.min(500, width * 1.35, Math.max(340, height - insets.top - insets.bottom - 370));
  const deckSize = mobile
    ? { width: Math.min(width - 68, 360, mobileDeckHeight * 0.86), height: mobileDeckHeight, marginBottom: 18 }
    : {
        width: desktop ? 400 : Math.min(width - 48, 420),
        height: desktop ? Math.min(510, Math.max(390, height - 345)) : Math.min(460, Math.max(300, height - 510)),
      };
  const headingStyle = [s.heading, !desktop && { fontSize: 30 }, width < mobileWidth && s.mobileHeading];
  const [tab, setTab] = useState<Tab>('discover');
  const [accessStatus, setAccessStatus] = useState<number>();
  const [state, setState] = useState<State | null>(null);
  const [recommendations, setRecommendations] = useState<Movie[]>([]);
  const [query, setQuery] = useState('');
  const [searchDeck, setSearchDeck] = useState<SearchDeck | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const [error, setError] = useState('');
  const [toast, setToast] = useState('');
  const [details, setDetails] = useState<Movie | null>(null);
  const [override, setOverride] = useState<Preferences>();
  const activeFilters = override ?? state?.preferences;
  const [filters, setFilters] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  useEffect(() => { if (desktop) setAccountOpen(false); }, [desktop]);
  const [listFilter, setListFilter] = useState<ListFilter>({ category: 'saved', scope: 'all' });
  const [search, setSearch] = useState('');
  const position = useRef(new Animated.ValueXY()).current;
  const voted = new Set(state?.votes.map(v => v.movie.id));
  const movies = searchDeck ? (searchDeck.result?.movies ?? []).filter(m => !voted.has(m.id)) : recommendations;
  const movie = movies[0];
  const searching = !!searchDeck && !searchDeck.result && !searchDeck.error;

  const showError = useCallback((e: unknown) => {
    setError((e as Error).message);
    if (e instanceof AccessError) {
      setAccessStatus(e.status); setState(null); setRecommendations([]);
      setDetails(null); setFilters(false); setSearchDeck(null);
    }
  }, []);
  const others = useOtherWatchlists(tab === 'watchlist' && !!state, api.otherWatchlists, showError);
  const detailAction = state?.votes.find(v => v.movie.id === details?.id)?.action;
  const lists = useMemo(() => buildWatchlists(state?.votes ?? [], others.activity), [state?.votes, others.activity]);
  const savedCount = lists.saved.common.length + lists.saved.mine.length;
  const detailEntry = tab === 'watchlist' && details
    ? lists[listFilter.category].all.find(entry => entry.movie.id === details.id) : undefined;
  const loadDeck = useCallback(async (filters?: Preferences, bringBack?: number) => {
    const [nextState, nextMovies] = await Promise.all([api.state(), api.recommendations(filters, bringBack)]);
    setState(nextState); setRecommendations(nextMovies);
  }, [api]);
  const refresh = (bringBack?: number) => loadDeck(override, bringBack);
  const boot = useCallback(async () => {
    setLoading(true); setError(''); setAccessStatus(undefined);
    try { setOverride(undefined); await loadDeck(); } catch (e) { showError(e); }
    finally { setLoading(false); }
  }, [loadDeck, showError]);
  useEffect(() => { void boot(); }, [boot]);
  useEffect(() => { if (toast) { const timer = setTimeout(() => setToast(''), 3300); return () => clearTimeout(timer); } }, [toast]);

  const perform = async (task: () => Promise<void>) => {
    if (lock.current) return;
    lock.current = true; setBusy(true); setError('');
    try { await task(); } catch (e) { showError(e); }
    finally { lock.current = false; setBusy(false); position.setValue({ x: 0, y: 0 }); }
  };
  const findFilms = () => {
    const submitted = query.trim();
    if (!submitted) return;
    void perform(async () => {
      setSearchDeck({ query: submitted });
      try {
        const result = await api.searchMovies(submitted);
        setSearchDeck({ query: submitted, result });
      } catch (e) {
        if (e instanceof AccessError) throw e;
        setSearchDeck({ query: submitted, error: (e as Error).message });
      }
    });
  };
  const closeSearch = () => { setSearchDeck(null); setQuery(''); };
  const vote = (action: Action, target = movie) => {
    if (!target) return;
    void perform(async () => {
      try {
        await api.vote(target, action);
      } catch (e) {
        // A lost response can mean the server committed the vote.
        if (!(e instanceof AccessError)) await refresh();
        throw e;
      }
      if (!details && tab === 'discover') await new Promise<void>(resolve => Animated.timing(position, { toValue: { x: action === 'pass' ? -500 : action === 'like' ? 500 : 0, y: action === 'watched' ? -80 : 25 }, duration: 180, useNativeDriver: true }).start(() => resolve()));
      setDetails(null);
      if (tab === 'discover' && !searchDeck) {
        // Only the new deck is needed on each swipe. Reconcile history on opening Watchlist.
        setState(current => current && ({
          ...current, can_undo: true,
          votes: [{ movie: target, action }, ...current.votes.filter(v => v.movie.id !== target.id)],
        }));
        setRecommendations(current => current.filter(m => m.id !== target.id));
        setRecommendations(await api.recommendations(override));
      } else {
        await refresh();
      }
      if (tab !== 'discover') {
        setToast(action === 'like' ? `${target.title} added to your watchlist` : action === 'watched' ? `${target.title} marked as watched`
          : tab === 'watchlist' ? `${target.title} added to Passed` : 'Passed. On to the next pick.');
      }
    });
  };
  const removeFromWatchlist = (target: Movie) => void perform(async () => {
    await api.removeFromWatchlist(target.id);
    await refresh();
    setDetails(null);
    setToast(`${target.title} removed from your watchlist`);
  });
  const undo = () => void perform(async () => { const result = await api.undo(); await refresh(result.movie_id); });
  const callbacks = useRef({ vote, busy }); callbacks.current = { vote, busy };
  const pan = useRef(PanResponder.create({
    onMoveShouldSetPanResponder: (_, g) => !callbacks.current.busy && Math.abs(g.dx) > 12 && Math.abs(g.dx) > Math.abs(g.dy),
    onPanResponderMove: (_, g) => { position.setValue({ x: g.dx, y: g.dy * .12 }); },
    onPanResponderRelease: (_, g) => { if (Math.abs(g.dx) > 95) callbacks.current.vote(g.dx > 0 ? 'like' : 'pass'); else Animated.spring(position, { toValue: { x: 0, y: 0 }, useNativeDriver: true }).start(); },
    onPanResponderTerminate: () => Animated.spring(position, { toValue: { x: 0, y: 0 }, useNativeDriver: true }).start(),
  })).current;
  useEffect(() => {
    if (Platform.OS !== 'web' || accountOpen) return;
    const handler = (event: KeyboardEvent) => {
      if (tab !== 'discover' || filters || details || busy || ['INPUT', 'TEXTAREA', 'BUTTON'].includes((event.target as HTMLElement)?.tagName)) return;
      if (movie && event.key === 'ArrowLeft') { event.preventDefault(); vote('pass'); }
      if (movie && event.key === 'ArrowRight') { event.preventDefault(); vote('like'); }
      if (event.key.toLowerCase() === 'z' && state?.can_undo) undo();
    };
    window.addEventListener('keydown', handler); return () => window.removeEventListener('keydown', handler);
  });

  const savePreferences = (preferences: Preferences) => void perform(async () => {
    await api.preferences(preferences);
    setOverride(undefined);
    await loadDeck();
    closeSearch();
    setToast('Preferences saved.');
  });
  const applyFilters = (preferences: Preferences) => void perform(async () => {
    const picks = await api.recommendations(preferences);
    setRecommendations(picks);
    setOverride(preferences);
    setFilters(false);
  });
  const nav = (compact = false) => <View style={compact ? s.mobileNav : s.nav}>
    {([{ id: 'discover', label: 'Discover', icon: 'compass' }, { id: 'watchlist', label: 'Watchlist', icon: 'bookmark' }, { id: 'taste', label: 'Taste', icon: 'sliders' }] as const).map(item => <Pressable key={item.id} accessibilityRole="tab" accessibilityState={{ selected: tab === item.id }} onPress={() => {
      if (item.id === 'watchlist' && tab !== 'watchlist' && state) void perform(refresh);
      setTab(item.id);
    }} style={[compact ? s.mobileNavItem : s.navItem, tab === item.id && (compact ? {} : s.navSelected)]}>
      <Icon name={item.icon} size={compact ? 22 : 19} color={tab === item.id ? C.accent : C.muted} /><Text style={[compact ? s.mobileNavLabel : s.navLabel, tab === item.id && { color: C.accent }]}>{item.label}</Text>
      {!compact && item.id === 'watchlist' && <View style={s.count} accessibilityLabel={`${savedCount} saved by you`}>
        <Icon name="user" size={11} /><Text style={s.countText}>{savedCount}</Text>
      </View>}
    </Pressable>)}
  </View>;
  const closeAccount = () => setAccountOpen(false);
  const handleSignOut = () => { closeAccount(); void perform(signOut); };

  return <SafeAreaView style={s.root}><StatusBar barStyle="light-content" backgroundColor={C.bg} /><View style={s.shell}>
    {desktop && <View style={s.sidebar}>
      <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={{ paddingBottom: 20 }}>
        <View style={s.brand}><View style={s.brandMark}><Icon name="aperture" color={C.bg} size={25} /></View><Text style={s.brandText}>MoWe<Text style={{ color: C.accent }}>.</Text></Text></View>
        {nav()}
      </ScrollView>
      <View style={[s.row, s.profile]}>
        <Text numberOfLines={1} style={s.profileName}>{email ?? 'Google account'}</Text>
        <IconButton label="Sign out" icon="log-out" disabled={busy} onPress={handleSignOut} />
      </View>
    </View>}
    <View style={s.main}>
      {!desktop && <View style={[s.row, s.mobileHeader]}>
        <Icon name="aperture" color={C.accent} size={27} />
        <Text style={[s.brandText, { fontSize: 26 }]}>MoWe<Text style={{ color: C.accent }}>.</Text></Text>
        <Pressable accessibilityRole="button" accessibilityLabel="My account" accessibilityState={{ expanded: accountOpen }}
          onPress={() => setAccountOpen(true)} style={s.accountButton}>
          {({ pressed }) => <View style={[s.avatar, (pressed || accountOpen) && { borderColor: C.accent }]}>
            {email ? <Text style={s.avatarInitial} maxFontSizeMultiplier={1.5}>{email[0]?.toUpperCase()}</Text>
              : <Icon name="user" size={17} color={C.accent} />}
          </View>}
        </Pressable>
        <Modal visible={accountOpen} transparent animationType="fade" onRequestClose={closeAccount}>
          <SafeAreaView style={s.accountOverlay}>
            <Pressable accessibilityRole="button" accessibilityLabel="Close account menu" onPress={closeAccount} style={StyleSheet.absoluteFill} />
            <View style={s.accountMenu} onAccessibilityEscape={closeAccount}>
              <View style={s.accountInfo}>
                <Text style={s.smallMuted}>My account</Text>
                <Text selectable style={s.accountEmail}>{email || 'Google account'}</Text>
              </View>
              <Button label="Sign out" icon="log-out" style={s.signOutButton} disabled={busy} onPress={handleSignOut} />
            </View>
          </SafeAreaView>
        </Modal>
      </View>}
      {loading ? <View style={s.center}><ActivityIndicator color={C.accent} size="large" /><Text style={s.muted}>Setting the scene…</Text></View> : !state ? <View style={s.center}><Icon name={accessStatus ? "lock" : "wifi-off"} size={36} /><Text style={s.sectionTitle}>{accessStatus === 403 ? "Access pending" : accessStatus === 401 ? "Sign in again" : "Couldn't load your cinema"}</Text><Text style={[s.muted, { maxWidth: 400, textAlign: 'center' }]}>{error}</Text><Button label="Try again" primary onPress={() => void boot()} /></View> : <>
        {!!error && <View accessibilityRole="alert" style={s.errorBanner}><Icon name="alert-circle" color={C.pink} /><Text style={[s.smallMuted, { flex: 1, color: C.pink }]}>{error}</Text><IconButton label="Reload titles" icon="refresh-cw" disabled={busy} onPress={() => void perform(refresh)} /><Pressable accessibilityLabel="Dismiss error" onPress={() => setError('')}><Icon name="x" /></Pressable></View>}
        <ScrollView key={tab} keyboardShouldPersistTaps="handled" contentContainerStyle={[s.content, !desktop && { padding: 20 }]}>
          {tab === 'discover' && <>
            <Text style={headingStyle}>Find next movie<Text style={{ color: C.accent }}>.</Text></Text>
            <View style={s.filmSearch}>
              <View style={s.searchBox}>
                <Icon name="search" size={18} />
                <TextInput accessibilityLabel="Describe the movies you want to find" placeholder="Polish films from 2025 rated above 7…" placeholderTextColor={C.muted}
                  value={query} onChangeText={setQuery} maxLength={500} returnKeyType="search" onSubmitEditing={findFilms}
                  style={s.searchInput} />
              </View>
              {!searchDeck && <IconButton label="Filters" icon="sliders" onPress={() => setFilters(true)} />}
              <Button label="Search" primary disabled={busy || !query.trim()} onPress={findFilms} />
            </View>
            {searchDeck && <View style={s.searchSummary}>
              <View style={{ flex: 1 }}><Text style={s.panelTitle}>{searchDeck.query}</Text>
                {!!searchDeck.result && <Text accessibilityLiveRegion="polite" style={s.panelDescription}>
                  {[...searchDeck.result.filters, `${movies.length} to explore`].join('   ·   ')}
                </Text>}
              </View>
              <Button label="Back to picks" small disabled={busy} onPress={closeSearch} />
            </View>}
            <View style={s.discovery}>
              <View style={[s.deck, deckSize]}>
                {movie ? <><View style={[s.ghostCard, { transform: [{ rotate: '3deg' }] }]} /><View style={[s.ghostCard, { transform: [{ rotate: '-2deg' }], backgroundColor: '#272a28' }]} />
                  <Animated.View {...pan.panHandlers} style={[s.movieCard, { transform: [{ translateX: position.x }, { translateY: position.y }, { rotate: position.x.interpolate({ inputRange: [-300, 0, 300], outputRange: ['-14deg', '0deg', '14deg'] }) }] }]}>
                    <Artwork backdrop key={movie.id} movie={movie} style={StyleSheet.absoluteFill} />
                    <LinearGradient colors={['#00000022', '#00000000', '#10111344', '#101113f5']} locations={[0, .35, .52, 1]} style={StyleSheet.absoluteFill} />
                    <View style={[s.cardTop, (mobile || !searchDeck) && { justifyContent: 'flex-end' }]}>
                      {!mobile && searchDeck && <View style={s.forYouPill}><Icon name="zap" size={12} color={C.accent} /><Text style={s.forYouText}>SCREENWARD</Text></View>}
                      <View style={s.rating}><Icon name="star" size={13} color={C.accent} /><Text style={s.ratingText}>{ratingText(movie)}</Text></View>
                    </View>
                    <Animated.View pointerEvents="none" style={[s.swipeStamp, { left: 25, borderColor: C.accent, opacity: position.x.interpolate({ inputRange: [0, 90], outputRange: [0, 1], extrapolate: 'clamp' }), transform: [{ rotate: '-14deg' }] }]}><Text style={[s.stampText, { color: C.accent }]}>WATCH IT</Text></Animated.View>
                    <Animated.View pointerEvents="none" style={[s.swipeStamp, { right: 25, borderColor: C.pink, opacity: position.x.interpolate({ inputRange: [-90, 0], outputRange: [1, 0], extrapolate: 'clamp' }), transform: [{ rotate: '14deg' }] }]}><Text style={[s.stampText, { color: C.pink }]}>PASS</Text></Animated.View>
                    <View style={[s.cardBottom, mobile && { left: 16, right: 16, bottom: 10 }]}>
                      <MovieTitles movie={movie} variant="discover" mobile={mobile} />
                      <Text style={[s.movieMeta, mobile && { marginTop: 4 }]}>{movieMeta(movie, true)}</Text>
                      {movie.series && <Text style={s.seriesSummary}>{seriesCounts(movie.series)} · {movie.series.status}</Text>}
                      <View style={[s.cardDivider, mobile && { marginTop: 8, marginBottom: 4 }]} />
                      <View style={s.cardFooter}>
                        <Text numberOfLines={1} style={s.director}>{movie.series
                          ? (movie.series.creators?.length ? `Created by ${movie.series.creators.join(', ')}` : movie.series.type)
                          : movie.director ? `A film by ${movie.director}` : ''}</Text>
                        <Pressable accessibilityRole="button" accessibilityLabel={`Details about ${movieTitles(movie).primary}`} onPress={() => setDetails(movie)} style={s.infoButton}><Icon name="info" size={21} color={C.text} /></Pressable>
                      </View>
                    </View>
                  </Animated.View></> : searchDeck ? <View style={s.emptyDeck}>
                    {searching ? <><ActivityIndicator size="large" color={C.accent} /><Text style={s.muted}>Searching for films…</Text></>
                      : searchDeck.error ? <><Icon name="alert-circle" size={30} color={C.pink} /><Text accessibilityRole="alert" style={s.emptySearchText}>{searchDeck.error}</Text></>
                      : <><Icon name="film" size={30} color={C.accent} /><Text style={s.sectionTitle}>{searchDeck.result?.movies.length ? 'All caught up.' : 'No films found.'}</Text>
                        <Text style={s.emptySearchText}>{searchDeck.result?.movies.length ? 'You’ve already rated these films.' : 'Try a different year, genre or rating.'}</Text></>}
                  </View> : busy ? <View style={s.emptyDeck}>
                    <ActivityIndicator accessibilityLabel="Loading titles" color={C.accent} />
                  </View> : !state.catalogue_size ? <View style={s.emptyDeck}>
                    <View style={s.emptyIcon}><Icon name="film" size={35} color={C.accent} /></View>
                    <Text style={s.sectionTitle}>No titles in the catalogue yet.</Text>
                    <Text style={s.emptySearchText}>Try a search or check back after the first import.</Text>
                    <Button label="Refresh catalogue" icon="refresh-cw" style={{ alignSelf: 'center' }} onPress={() => void perform(refresh)} />
                  </View> : <View style={s.emptyDeck}>
                    <View style={s.emptyIcon}><Icon name="check" size={35} color={C.accent} /></View>
                    <Text style={s.sectionTitle}>That's a wrap.</Text>
                    <Text style={s.emptySearchText}>{activeFilters && filtersChanged(activeFilters, emptyFilters)
                      ? 'No more titles fit these filters. Try opening up your options.'
                      : 'You’ve explored this collection. Pick something from your watchlist.'}</Text>
                    <Button label="Adjust filters" icon="sliders" style={Platform.OS === 'web' && { alignSelf: 'center' }} onPress={() => setFilters(true)} />
                  </View>}
              </View>
              <View style={[s.actions, mobile && { gap: 18 }]}>
                <ActionButton compact={mobile} icon="rotate-ccw" label="Undo" color="#bdada0" onPress={undo} disabled={busy || !state.can_undo} />
                <ActionButton compact={mobile} icon="x" label="Pass" color={C.pink} large onPress={() => vote('pass')} disabled={busy || !movie} />
                <ActionButton compact={mobile} icon="heart" label="Watch it" color={C.bg} fill={C.accent} large onPress={() => vote('like')} disabled={busy || !movie} />
                <ActionButton compact={mobile} icon="check" label="Seen it" color="#aebdff" onPress={() => vote('watched')} disabled={busy || !movie} />
              </View>
            </View>
          </>}
          {tab === 'watchlist' && <Watchlist
            lists={lists} others={others}
            filter={listFilter} onFilter={setListFilter} search={search} onSearch={setSearch}
            onDetails={setDetails} onDiscover={() => setTab('discover')}
          />}
          {tab === 'taste' && <>
            <Text style={headingStyle}>Your kind of cinema<Text style={{ color: C.accent }}>.</Text></Text>
            <View style={s.preferencesPanel}>
              <PreferenceForm screen="taste" preferences={state.preferences} genres={state.genres} busy={busy} onSave={savePreferences} />
            </View>
          </>}
          {!mobile && <View style={s.footer}>
            <Text style={s.smallMuted} numberOfLines={1}>This app uses data provided by</Text>
            <Image source={require('./assets/tmdb.png')} accessibilityLabel="TMDB" resizeMode="contain" style={s.tmdbLogo} />
          </View>}
        </ScrollView>
      </>}
      {!desktop && nav(true)}
    </View>
  </View>
  {!!toast && <View pointerEvents="none" accessibilityLiveRegion="polite" style={[s.toast, !desktop && { bottom: 85 + insets.bottom }]}><Icon name="check-circle" size={18} color={C.accent} /><Text style={s.toastText}>{toast}</Text></View>}
  <Modal visible={filters} transparent animationType="fade" onRequestClose={() => setFilters(false)}>
    <View style={s.modalBackdrop}>
      <View style={s.modalPanel}>
        <View style={s.modalHeader}>
          <Text style={s.sectionTitle}>Set the scene</Text>
          <Pressable accessibilityRole="button" accessibilityLabel="Close filters" onPress={() => setFilters(false)} style={s.closeButton}>
            <Icon name="x" color={C.text} />
          </Pressable>
        </View>
        {filters && state && <PreferenceForm screen="discover" preferences={override ?? state.preferences}
          genres={state.genres} busy={busy} onSave={applyFilters} error={error} />}
      </View>
    </View>
  </Modal>
  <Modal visible={!!details} transparent animationType="fade" onRequestClose={() => setDetails(null)}><View style={s.modalBackdrop}>{details && <View style={[s.modalPanel, { padding: 0 }]}><ScrollView><View style={s.detailHero}><Artwork backdrop key={details.id} movie={details} style={StyleSheet.absoluteFill} /><LinearGradient colors={['transparent', C.panel]} style={StyleSheet.absoluteFill} /><Pressable accessibilityRole="button" accessibilityLabel="Close movie details" onPress={() => setDetails(null)} style={[s.closeButton, s.detailClose]}><Icon name="x" color={C.text} /></Pressable><View style={s.detailHeroText}>
      <MovieTitles movie={details} variant="detail" />
      <ScrollView horizontal showsHorizontalScrollIndicator={false}>
        <Text style={s.movieMeta}>{detailMeta(details)}</Text>
      </ScrollView>
    </View></View>
    <View style={s.detailBody}>
      {detailEntry && <View style={{ marginBottom: 15 }}><ActivityBadge entry={detailEntry} /></View>}
      <MovieInfo movie={details} />
      <MovieDetailActions action={detailAction} busy={busy}
        onVote={action => vote(action, details)} onUnsave={() => removeFromWatchlist(details)} />
      {!!error && <Text accessibilityRole="alert" style={{ color: C.pink, marginTop: 15 }}>{error}</Text>}
    </View>
  </ScrollView></View>}</View></Modal>
  </SafeAreaView>;
}

function MovieDetailActions({ action, busy, onVote, onUnsave }: {
  action?: Action; busy: boolean; onVote: (action: Action) => void; onUnsave: () => void;
}) {
  const { width, fontScale } = useWindowDimensions();
  const style = [s.detailButton, width / fontScale < 375 && s.stackedAction];
  return <View style={[s.row, { marginTop: 26 }]}>
    {action === 'like'
      ? <Button label="Unsave" icon="minus-circle"
          primary style={style} disabled={busy} onPress={onUnsave} />
      : <Button label="Save" icon="heart"
          primary style={style} disabled={busy} onPress={() => onVote('like')} />}
    {action !== 'watched' && <Button label="Seen it" icon="check" fill="#c5acff"
      style={style} disabled={busy} onPress={() => onVote('watched')} />}
    {action !== 'pass' && <Button label="Pass" icon="x" fill="#ff8e98"
      style={style} disabled={busy} onPress={() => onVote('pass')} />}
  </View>;
}

function ActivityBadge({ entry }: { entry: WatchlistEntry }) {
  const { scope, badge } = entry;
  return <View style={[s.savedBadge, { backgroundColor: scope === 'common' ? C.accent : scope === 'mine' ? C.text : '#bdcaff' }]}>
    <Icon name={scope === 'common' ? 'users' : scope === 'mine' ? 'user' : 'heart'} size={13} color={C.bg} />
    <Text style={s.savedBadgeText}>{badge}</Text>
  </View>;
}

const categories = [
  { id: 'saved', label: 'Saved', icon: 'bookmark' },
  { id: 'watched', label: 'Watched', icon: 'check' },
  { id: 'passed', label: 'Passed', icon: 'x' },
] as const;
const scopes = [
  { id: 'common', label: 'Both' },
  { id: 'mine', label: 'Yours' }, { id: 'beloved', label: 'Your beloved' },
] as const;

function Watchlist({ lists, others, filter, onFilter, search, onSearch, onDetails, onDiscover }: {
  lists: Watchlists; others: ReturnType<typeof useOtherWatchlists>;
  filter: ListFilter; onFilter: (filter: ListFilter) => void; search: string; onSearch: (value: string) => void;
  onDetails: (movie: Movie) => void; onDiscover: () => void;
}) {
  const { width } = useWindowDimensions();
  const compact = width < mobileWidth;
  const filterText = compact && { fontSize: width < 360 ? 10 : 11 };
  const query = search.trim().toLowerCase();
  const { category, scope } = filter;
  const group = lists[category];
  const films = group[scope].filter(({ movie }) =>
    movie.title.toLowerCase().includes(query) || movie.title_pl?.toLowerCase().includes(query));
  const pending = others.loading || others.failed;
  const emptyHint = {
    all: `Films you or your beloved have ${category} will appear here.`,
    common: `Films you’ve both ${category} will appear here.`,
    mine: `Films only you have ${category} will appear here.`,
    beloved: `Films only your beloved has ${category} will appear here.`,
  }[scope];

  return <>
    <View style={s.listTools}>
      <Text style={[s.heading, compact && s.mobileHeading, { marginBottom: 0 }]}>Watchlist<Text style={{ color: C.accent }}>.</Text></Text>
      <View style={s.row}>
        <View style={s.searchBox}>
          <Icon name="search" size={17} />
          <TextInput accessibilityLabel="Search watchlist" placeholder="Find a film…" placeholderTextColor={C.muted}
            value={search} onChangeText={onSearch} style={s.searchInput} />
        </View>
        <Pressable accessibilityRole="button" accessibilityLabel="Refresh your beloved’s picks" disabled={others.loading}
          onPress={others.reload} style={s.refreshButton}>
          {others.loading ? <ActivityIndicator size="small" color={C.accent} /> : <Icon name="refresh-cw" size={16} color={C.text} />}
        </Pressable>
      </View>
    </View>
    <View style={s.categories}>
      {categories.map(({ id, label, icon }) => {
        const selected = category === id;
        const count = pending ? '–' : lists[id].all.length;
        return <Pressable key={id} accessibilityRole="button" accessibilityState={{ selected }}
          accessibilityLabel={`${label} ${count}`}
          onPress={() => onFilter({ category: id, scope: 'all' })}
          style={[s.category, compact && { flex: 1, paddingHorizontal: 0 }, selected && { borderBottomColor: C.accent }]}>
          {width >= 420 && <Icon name={icon} size={13} color={selected ? C.accent : C.muted} />}
          <Text style={[s.categoryLabel, selected && { color: C.accent }]}>{label}</Text>
          <Text style={[s.filterCount, selected && { color: C.accent }]}>{count}</Text>
        </Pressable>;
      })}
    </View>
    <View style={s.listFilters}>
      {scopes.map(({ id, label }) => {
        const selected = scope === id;
        const count = pending ? '–' : group[id].length;
        return <Pressable key={id} accessibilityRole="button" accessibilityState={{ selected }}
          accessibilityLabel={`${label} ${count}`}
          onPress={() => onFilter({ category, scope: selected ? 'all' : id })}
          style={[s.listFilter, compact && s.compactFilter, selected && s.chipSelected]}>
          <Text numberOfLines={1} style={[s.filterLabel, filterText, selected && { color: C.accent }]}>{label}</Text>
          <Text numberOfLines={1} style={[s.filterCount, filterText, selected && { color: C.accent }]}>{count}</Text>
        </Pressable>;
      })}
    </View>
    {others.failed && <View accessibilityRole="alert" style={[s.row, { marginBottom: 22 }]}>
      <Icon name="alert-circle" size={16} color={C.pink} />
      <Text style={[s.smallMuted, { color: C.pink, flex: 1 }]}>Couldn’t load your beloved’s picks.</Text>
      <Button small label="Try again" onPress={others.reload} />
    </View>}
    <View style={[s.movieGrid, { columnGap: width >= 1050 ? '2.5%' : width > 650 ? '3%' : '4%' }]}>
      {films.map(entry => {
        const { movie, badge } = entry;
        return <Pressable key={movie.id} accessibilityRole="button" accessibilityLabel={`Details about ${movieTitles(movie).primary}. ${badge}`}
          onPress={() => onDetails(movie)} style={[s.savedMovie, { width: width >= 1050 ? '23%' : width > 650 ? '31%' : '48%' }]}>
          <View>
            <Artwork movie={movie} style={s.savedPoster} />
            <View style={s.savedRating}><Icon name="star" size={11} color={C.accent} /><Text style={s.savedRatingText}>{ratingText(movie)}</Text></View>
            <View style={s.posterBadge}><ActivityBadge entry={entry} /></View>
          </View>
          <MovieTitles movie={movie} variant="saved" />
          <Text style={s.smallMuted}>{movieMeta(movie)}</Text>
        </Pressable>;
      })}
    </View>
    {!films.length && !pending && <View style={s.listEmpty}>
      <Icon name={query ? 'search' : 'film'} size={38} color={C.accent} />
      <Text style={[s.sectionTitle, { textAlign: 'center' }]}>{query ? 'No titles found' : 'No titles here yet'}</Text>
      <Text style={s.emptySearchText}>{query ? 'Try another title.' : emptyHint}</Text>
      {!query && scope !== 'beloved' && (
        <View>
          <Button label="Discover" primary onPress={onDiscover} />
        </View>
      )}
    </View>}
  </>;
}

function ActionButton({ compact, icon, label, color, fill, large, disabled, onPress }: { compact: boolean; icon: IconName; label: string; color: string; fill?: string; large?: boolean; disabled?: boolean; onPress: () => void }) {
  const size = large ? 52 : 40;
  const iconSize = compact ? (large ? 23 : 17) : (large ? 28 : 20);
  return <View style={[s.actionWrap, compact && { gap: 5 }]}>
    <Pressable hitSlop={compact ? 4 : undefined} accessibilityRole="button" accessibilityLabel={label} disabled={disabled} onPress={onPress}
      style={({ pressed }) => [s.actionCircle, large && s.actionLarge, compact && { width: size, height: size }, fill ? { backgroundColor: fill, borderColor: fill } : {}, disabled && { opacity: .3 }, pressed && !disabled && { transform: [{ scale: 1.07 }] }]}>
      <Icon name={icon} size={iconSize} color={color} />
    </Pressable>
    <Text style={s.actionLabel}>{label}</Text>
  </View>;
}

const emptyFilters: Preferences = { genres: [], media_types: [], languages: [], vod: [], min_year: null, min_rating: 0, max_runtime: 240 };
const filterGroups = [
  { key: 'media_types', title: 'TYPE', options: ['movie', 'tv'] },
  { key: 'languages', title: 'ORIGINAL LANGUAGE', options: ['PL', 'EN', 'Others'] },
  { key: 'vod', title: 'VOD IN PL', options: ['Netflix', 'HBO Max', 'Amazon Video', 'Amazon Prime Video', 'Player', 'CANAL+', 'Premiery Canal+', 'TVP'] },
] as const;

function filtersChanged(a: Preferences, b: Preferences) {
  return a.min_year !== b.min_year || a.min_rating !== b.min_rating || a.max_runtime !== b.max_runtime ||
    (['genres', 'media_types', 'languages', 'vod'] as const).some(key =>
      a[key].length !== b[key].length || a[key].some(value => !b[key].includes(value)));
}

type PreferenceFormProps = {
  screen: 'taste' | 'discover'; preferences: Preferences; genres: string[];
  busy: boolean; error?: string; onSave: (value: Preferences) => void;
};

function PreferenceForm(props: PreferenceFormProps) {
  const { preferences, genres } = props;
  const [draft, setDraft] = useState(preferences);
  useEffect(() => setDraft(preferences), [preferences]);
  const invalidYear = draft.min_year !== null && draft.min_year < 1000;
  const isTaste = props.screen === 'taste';
  const groups = [...filterGroups, { key: 'genres' as const, title: 'GENRES', options: genres }];

  const fields = <View>
    {!isTaste && <Text style={s.formTitle}>What are you in the mood for?</Text>}
    <Text style={s.panelDescription}>{isTaste ? 'Discover starts with these preferences.' : 'Changes apply until you reload the app.'} Leave a group empty to include all options.</Text>
    {groups.map(({ key, title, options }) => <View key={key}>
      <Text style={s.formLabel}>{title}</Text>
      <View style={s.chips}>
        {options.map(value => {
          const selected = draft[key].includes(value);
          const label = key === 'media_types' ? (value === 'movie' ? 'Movie' : 'Series') : value;
          return <Chip key={value} text={label} selected={selected}
            onPress={() => setDraft({ ...draft, [key]: selected ? draft[key].filter(v => v !== value) : [...draft[key], value] })} />;
        })}
      </View>
      {key === 'languages' && <>
        <Text style={s.formLabel}>MINIMUM RELEASE YEAR</Text>
        <TextInput accessibilityLabel="Minimum release year" style={s.yearInput}
          keyboardType="number-pad" inputMode="numeric" maxLength={4} selectTextOnFocus
          placeholder="Any year" placeholderTextColor={C.muted} editable={!props.busy}
          value={draft.min_year?.toString() ?? ''}
          onChangeText={text => {
            if (/^(?:[1-9][0-9]{0,3})?$/.test(text)) setDraft({ ...draft, min_year: text ? Number(text) : null });
          }} />
        {invalidYear && <Text style={[s.smallMuted, { color: C.pink }]}>Enter a four-digit year or leave it empty.</Text>}
      </>}
    </View>)}
    <View>
      <Text style={s.formLabel}>HOW MUCH TIME DO YOU HAVE?</Text>
      <View style={s.chips}>
        {[{ text: 'Any length', value: 240 }, { text: 'Under 2 hours', value: 120 }, { text: '90 minutes', value: 90 }].map(option =>
          <Chip key={option.value} text={option.text} selected={draft.max_runtime === option.value}
            onPress={() => setDraft({ ...draft, max_runtime: option.value })} />)}
      </View>
    </View>
    <Text style={s.formLabel}>MINIMUM RATING</Text>
    <View style={s.ratingOptions}>
      {[[1, 2, 3, 4, 5], [6, 7, 8, 9, 10]].map(group => <View key={group[0]} style={s.ratingGroup}>
        {group.map(rating => {
          const selected = draft.min_rating === rating;
          return <Pressable key={rating} accessibilityRole="button" accessibilityState={{ selected }}
            aria-pressed={Platform.OS === 'web' ? selected : undefined}
            accessibilityHint={selected ? 'Remove minimum rating' : undefined} disabled={props.busy}
            onPress={() => setDraft({ ...draft, min_rating: selected ? 0 : rating })}
            style={({ pressed }) => [s.ratingOption, selected && { backgroundColor: C.accent }, pressed && { opacity: .8 }]}>
            <Text style={[s.buttonText, { color: selected ? C.bg : C.text }]}>{rating === 10 ? '10' : `${rating}+`}</Text>
          </Pressable>;
        })}
      </View>)}
    </View>
    {isTaste && filtersChanged(draft, preferences) && <Button label={props.busy ? 'Saving…' : 'Save preferences'} primary
      style={{ marginTop: 24 }} disabled={props.busy || invalidYear} onPress={() => props.onSave(draft)} />}
  </View>;
  if (isTaste) return fields;

  return <>
    <ScrollView>{fields}</ScrollView>
    {!!props.error && <Text accessibilityRole="alert" style={{ color: C.pink }}>{props.error}</Text>}
    <View style={[s.row, { marginTop: 18, flexWrap: 'wrap' }]}>
      <Button label={props.busy ? 'Searching…' : 'Search'} primary icon="search" disabled={props.busy || invalidYear} onPress={() => props.onSave(draft)} />
      <Button label="Clear filters" disabled={props.busy} onPress={() => setDraft(emptyFilters)} />
    </View>
  </>;
}

const s = StyleSheet.create({
  yearInput: { width: 120, paddingHorizontal: 14, paddingVertical: 11, backgroundColor: C.bg, color: C.text, fontSize: 15, borderRadius: 10, borderWidth: 1, borderColor: C.line },
  footer: { marginTop: 'auto', paddingTop: 32, flexDirection: 'row', justifyContent: 'center', alignItems: 'center', gap: 4 },
  seriesSummary: { color: C.accent, fontSize: 12, marginTop: 4, fontWeight: '600' },
  seasonsToggle: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', minHeight: 46 },
  seasonRow: { borderTopWidth: 1, borderTopColor: '#ffffff22', paddingVertical: 10, gap: 4 },
  tmdbLogo: { width: 85, height: 11 },
  filmSearch: { flexDirection: 'row', gap: 10, marginBottom: 22 },
  iconButton: { width: 44, minHeight: 44, paddingHorizontal: 0, paddingVertical: 0, alignSelf: 'stretch' },
  searchSummary: { flexDirection: 'row', alignItems: 'center', gap: 10, marginBottom: 22 },
  emptySearchText: { color: C.muted, fontSize: 14, lineHeight: 23, textAlign: 'center' },
  root: { flex: 1, backgroundColor: C.bg }, shell: { flex: 1, flexDirection: 'row' }, main: { flex: 1, minWidth: 0 },
  sidebar: { width: 232, borderRightWidth: 1, borderColor: C.line, paddingHorizontal: 22, paddingTop: 34, paddingBottom: 24, backgroundColor: '#141517' },
  brand: { flexDirection: 'row', alignItems: 'center', gap: 10, marginBottom: 55, paddingLeft: 10 }, brandMark: { backgroundColor: C.accent, width: 38, height: 38, borderRadius: 12, alignItems: 'center', justifyContent: 'center' }, brandText: { color: C.text, fontSize: 34, fontWeight: '800', letterSpacing: -1.6 },
  nav: { gap: 7 }, navItem: { flexDirection: 'row', alignItems: 'center', paddingVertical: 15, paddingHorizontal: 15, borderRadius: 10, gap: 12 }, navSelected: { backgroundColor: '#252a1d' }, navLabel: { color: '#a5a5aa', fontWeight: '500', fontSize: 13 }, count: { marginLeft: 'auto', flexDirection: 'row', alignItems: 'center', gap: 4, backgroundColor: '#30312d', paddingHorizontal: 7, paddingVertical: 2, borderRadius: 5 }, countText: { color: C.muted, fontSize: 11 },
  profile: { borderTopWidth: 1, borderColor: C.line, paddingTop: 18 },
  profileName: { flex: 1, color: C.text, fontSize: 12 },
  mobileHeader: { minHeight: mobileHeaderHeight, borderBottomWidth: 1, borderColor: C.line, paddingHorizontal: 20 },
  accountButton: { marginLeft: 'auto', marginRight: -4, width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  avatar: { width: 36, height: 36, borderRadius: 18, backgroundColor: '#222327', borderWidth: 1, borderColor: '#3a3b3f', alignItems: 'center', justifyContent: 'center' },
  avatarInitial: { color: C.accent, fontSize: 15, fontWeight: '700' },
  accountOverlay: { flex: 1, alignItems: 'flex-end', backgroundColor: '#00000033' },
  accountMenu: { marginTop: mobileHeaderHeight, marginHorizontal: 20, width: 264, maxWidth: '88%', backgroundColor: C.panel, borderRadius: 14, borderWidth: 1, borderColor: '#3a3b3f', overflow: 'hidden' },
  accountInfo: { paddingHorizontal: 16, paddingVertical: 14, gap: 4, borderBottomWidth: 1, borderColor: C.line },
  accountEmail: { color: C.text, fontSize: 14 },
  signOutButton: { alignSelf: 'stretch', justifyContent: 'flex-start', minHeight: 46, borderWidth: 0, borderRadius: 0, paddingHorizontal: 16 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 9 }, smallMuted: { color: C.muted, fontSize: 11, lineHeight: 16 }, muted: { color: C.muted, fontSize: 14, lineHeight: 23 },
  content: { paddingHorizontal: 42, paddingTop: 34, paddingBottom: 24, maxWidth: 1280, width: '100%', alignSelf: 'center', flexGrow: 1 },
  heading: { marginBottom: 24, color: C.text, fontSize: 36, letterSpacing: -1.4, fontWeight: '600' },
  mobileHeading: { marginBottom: 16, fontSize: 24, letterSpacing: -0.8 },
  button: { borderWidth: 1, borderColor: '#37383c', borderRadius: 8, paddingHorizontal: 17, paddingVertical: 13, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 9, alignSelf: 'flex-start', backgroundColor: '#1c1d20' },
  buttonText: { fontWeight: '600', fontSize: 12 },
  detailButton: { flex: 1, gap: 5, paddingHorizontal: 3, minHeight: 44 },
  stackedAction: { flexDirection: 'column', paddingVertical: 9 },
  mobileMovieTitle: { fontSize: 26, lineHeight: 29, letterSpacing: -0.6 },
  discovery: { alignItems: 'center' }, deck: { marginTop: 3, marginBottom: 26 }, ghostCard: { ...StyleSheet.absoluteFillObject, backgroundColor: '#22242a', borderRadius: 20, margin: 2, borderWidth: 1, borderColor: '#3a3b3b' }, movieCard: { flex: 1, borderRadius: 18, overflow: 'hidden', backgroundColor: '#3a474b', borderWidth: 1, borderColor: '#555a56', shadowColor: '#000', shadowOffset: { width: 0, height: 15 }, shadowOpacity: .3, shadowRadius: 24 }, cardTop: { flexDirection: 'row', justifyContent: 'space-between', padding: 18 }, forYouPill: { backgroundColor: '#111613cc', paddingHorizontal: 10, paddingVertical: 7, borderRadius: 6, flexDirection: 'row', alignItems: 'center', gap: 6 }, forYouText: { fontSize: 8, color: '#e7ecd9', letterSpacing: 1, fontWeight: '700' }, rating: { flexDirection: 'row', gap: 5, backgroundColor: '#101113c9', paddingHorizontal: 9, paddingVertical: 6, borderRadius: 6, alignItems: 'center' }, ratingText: { color: C.text, fontSize: 12, fontWeight: '600' }, cardBottom: { position: 'absolute', left: 24, right: 24, bottom: 19 }, movieTitle: { color: '#fff', fontSize: 39, letterSpacing: -1.4, fontWeight: '700', lineHeight: 44 }, movieMeta: { color: '#d3d2cc', fontSize: 11, lineHeight: 20, marginTop: 10 }, cardDivider: { height: 1, backgroundColor: '#ffffff29', marginTop: 17, marginBottom: 10 }, cardFooter: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }, director: { color: '#b4b4b3', fontSize: 10, flex: 1 }, infoButton: { padding: 6 }, swipeStamp: { position: 'absolute', top: 100, padding: 12, borderWidth: 3, borderRadius: 5 }, stampText: { fontSize: 27, fontWeight: '900' },
  actions: { flexDirection: 'row', alignItems: 'center', gap: 22 }, actionWrap: { alignItems: 'center', gap: 9 }, actionCircle: { borderWidth: 1, borderColor: '#37383d', backgroundColor: '#1c1d21', width: 47, height: 47, borderRadius: 25, alignItems: 'center', justifyContent: 'center' }, actionLarge: { width: 63, height: 63, borderRadius: 32 }, actionLabel: { color: '#939395', fontSize: 10 },
  panelTitle: { color: '#e0e0da', fontSize: 13, fontWeight: '600' }, panelDescription: { color: C.muted, fontSize: 12, lineHeight: 20, marginTop: 9, marginBottom: 19 }, chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 }, chip: { paddingHorizontal: 12, paddingVertical: 9, borderWidth: 1, borderColor: '#37383c', borderRadius: 7, flexDirection: 'row', alignItems: 'center', gap: 6, backgroundColor: '#1f2124' }, chipSelected: { borderColor: '#626f3b', backgroundColor: '#2a301f' }, chipText: { color: '#bfc0bd', fontSize: 11 },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 20, padding: 30 }, sectionTitle: { color: C.text, fontSize: 22, fontWeight: '600', letterSpacing: -.5 }, emptyDeck: { flex: 1, borderRadius: 18, borderWidth: 1, borderColor: C.line, padding: 30, alignItems: 'center', justifyContent: 'center', gap: 20, backgroundColor: C.panel }, emptyIcon: { padding: 20, borderRadius: 45, backgroundColor: '#29311d' },
  mobileNav: { flexDirection: 'row', borderTopWidth: 1, borderColor: C.line, backgroundColor: '#17181b', paddingTop: 11, paddingBottom: 12 }, mobileNavItem: { flex: 1, alignItems: 'center', gap: 5 }, mobileNavLabel: { color: C.muted, fontSize: 10 },
  toast: { position: 'absolute', bottom: 25, alignSelf: 'center', maxWidth: '90%', backgroundColor: '#292d23', borderWidth: 1, borderColor: '#4b5838', borderRadius: 12, paddingHorizontal: 20, paddingVertical: 15, flexDirection: 'row', gap: 10, alignItems: 'center', shadowColor: '#000', shadowRadius: 10, shadowOpacity: .25 }, toastText: { color: C.text, fontSize: 12, flexShrink: 1 }, errorBanner: { margin: 15, padding: 15, backgroundColor: '#3a2329', borderRadius: 8, flexDirection: 'row', alignItems: 'center', gap: 10 },
  modalBackdrop: { flex: 1, backgroundColor: '#000000b8', alignItems: 'center', justifyContent: 'center', padding: 20 }, modalPanel: { width: '100%', maxWidth: 540, maxHeight: '90%', backgroundColor: C.panel, borderRadius: 18, padding: 28, borderWidth: 1, borderColor: '#3a3b3f', overflow: 'hidden' }, modalHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 24 }, closeButton: { width: 35, height: 35, alignItems: 'center', justifyContent: 'center', borderRadius: 20, backgroundColor: '#292a2e' }, formTitle: { fontSize: 16, color: C.text, fontWeight: '500' }, formLabel: { textTransform: 'uppercase', fontSize: 9, letterSpacing: 1.5, fontWeight: '600', color: '#aaaaad', marginTop: 30, marginBottom: 13 },
  detailHero: { minHeight: 285, justifyContent: 'flex-end', paddingTop: 60, overflow: 'hidden' }, detailClose: { position: 'absolute', top: 15, right: 15 }, detailHeroText: { marginBottom: 14, marginHorizontal: 20 }, detailTitle: { color: C.text, fontSize: 32, letterSpacing: -1, fontWeight: '700' }, detailBody: { padding: 28, paddingTop: 5 }, overview: { color: '#b9b9bd', fontSize: 14, lineHeight: 24, marginTop: 15, marginBottom: 10 }, detailLabel: { color: '#73767a', letterSpacing: 1.5, fontSize: 9, marginTop: 20 }, detailValue: { color: '#dddcd7', marginTop: 6, fontSize: 12, lineHeight: 20 },
  listTools: { gap: 14, marginBottom: 16 },
  categories: { flexDirection: 'row', borderBottomWidth: 1, borderBottomColor: C.line, marginBottom: 16 },
  category: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 4, paddingVertical: 10, paddingHorizontal: 12, borderBottomWidth: 2, borderBottomColor: 'transparent' },
  categoryLabel: { color: C.text, fontSize: 12, fontWeight: '600' },
  listFilters: { flexDirection: 'row', flexWrap: 'wrap', gap: 6, marginBottom: 22 },
  listFilter: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8, paddingVertical: 11, paddingHorizontal: 13, borderRadius: 8, borderWidth: 1, borderColor: C.line, backgroundColor: C.panel },
  compactFilter: { flexGrow: 1, gap: 4, paddingVertical: 8, paddingHorizontal: 3 },
  filterLabel: { color: C.text, fontSize: 12, fontWeight: '500', textAlign: 'center' },
  filterCount: { color: C.muted, fontSize: 11, fontWeight: '600' },
  refreshButton: { width: 40, height: 40, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: C.line, borderRadius: 8, backgroundColor: C.panel },
  posterBadge: { position: 'absolute', left: 8, right: 8, bottom: 8, alignItems: 'flex-start' },
  savedBadge: { alignSelf: 'flex-start', flexDirection: 'row', alignItems: 'center', gap: 5, paddingVertical: 6, paddingHorizontal: 9, borderRadius: 6, maxWidth: '100%' },
  savedBadgeText: { color: C.bg, fontSize: 11, fontWeight: '700', flexShrink: 1 },
  searchBox: { flex: 1, minWidth: 0, flexDirection: 'row', alignItems: 'center', gap: 9, paddingHorizontal: 13, borderWidth: 1, borderColor: C.line, borderRadius: 8, backgroundColor: C.panel },
  searchInput: { flex: 1, minWidth: 0, color: C.text, fontSize: 12, paddingVertical: 12, outlineWidth: 0 } as any,
  movieGrid: { flexDirection: 'row', flexWrap: 'wrap', rowGap: 20 },
  savedMovie: { marginBottom: 10 },
  savedPoster: { width: '100%', aspectRatio: 2 / 3, borderRadius: 10 },
  savedRating: { position: 'absolute', top: 10, right: 10, backgroundColor: '#101113dd', padding: 6, borderRadius: 5, flexDirection: 'row', alignItems: 'center', gap: 4 },
  savedRatingText: { color: C.text, fontSize: 10 },
  savedTitle: { color: C.text, fontSize: 14, lineHeight: 20, fontWeight: '500', marginTop: 12, marginBottom: 4 },
  vodGrid: { flexDirection: 'row', flexWrap: 'wrap', columnGap: 8, rowGap: 14, paddingVertical: 12 },
  vodProvider: { alignItems: 'center', width: 76, gap: 6 },
  vodLogo: { width: 54, height: 54, borderRadius: 12, backgroundColor: C.line },
  vodFallback: { width: 76, justifyContent: 'center', paddingHorizontal: 3 },
  vodCaption: { textAlign: 'center', color: '#d3d2cc', fontSize: 11, lineHeight: 15 },
  heroSubtitle: { color: '#d3d2cc', fontSize: 14, lineHeight: 19, marginTop: 4 },
  savedSubtitle: { color: '#b9b9bd', fontSize: 12, lineHeight: 16, marginBottom: 4 },
  listEmpty: { paddingVertical: 80, gap: 20, alignItems: 'center' },
  preferencesPanel: { padding: 26, marginBottom: 24, backgroundColor: C.panel, borderWidth: 1, borderColor: C.line, borderRadius: 12 },
  ratingOptions: { flexDirection: 'row', flexWrap: 'wrap', maxWidth: 560, padding: 3, borderWidth: 1, borderColor: '#37383c', borderRadius: 10, backgroundColor: C.bg },
  ratingGroup: { flexDirection: 'row', flexBasis: 220, flexGrow: 1, flexShrink: 1 },
  ratingOption: { flex: 1, minHeight: 44, alignItems: 'center', justifyContent: 'center', borderRadius: 7 },
  artFallback: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 10, paddingTop: 38, paddingBottom: 54, gap: 8 },
  fallbackTitle: { color: '#ffffffbb', fontSize: 16, lineHeight: 20, textAlign: 'center', fontWeight: '600' },
});



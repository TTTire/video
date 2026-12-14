#!/usr/bin/env ruby
# frozen_string_literal: true

require 'pathname'

# 用法：ruby 工具/validate_package.rb <选题文件夹>
# 检查讲稿卡 + 发布清单（2026-11 起不写口播逐字稿和剪映版）。
# 分场景表的起始要点逐条核对交给 工具/video-render/scripts/scenes_from_checklist.py，这里只查列名。

topic_dir = Pathname(ARGV.fetch(0) do
  warn 'Usage: ruby 工具/validate_package.rb <topic-directory>'
  exit 2
end).expand_path

unless topic_dir.directory?
  warn "FAIL: topic directory not found: #{topic_dir}"
  exit 2
end

card_files = topic_dir.glob('*-讲稿卡.md')
checklist_files = topic_dir.glob('*-发布清单.md')

errors = []
errors << "expected 1 讲稿卡, found #{card_files.length}" unless card_files.length == 1
errors << "expected 1 publish checklist, found #{checklist_files.length}" unless checklist_files.length == 1

unless errors.empty?
  errors.each { |message| warn "FAIL: #{message}" }
  exit 1
end

card = card_files.first.read(encoding: 'UTF-8')
checklist = checklist_files.first.read(encoding: 'UTF-8')

# 讲稿卡：## 开头 → ## 第 1 章 → ## 第 2 章 → ## 第 3 章，每段下面顶格的 `1.` / `-` 是一条要点（规则同 video-render/scripts/card.py）
# 禁用词、句式只查这几段要讲的内容（「## 别说」里本来就列着禁用词）
sections = [] # [[段名, 要点数]]
current = nil
spoken = +''
point_han_count = 0
card.each_line do |line|
  if line.start_with?('## ')
    current = nil
    if line.match?(/\A##\s*开头/)
      current = ['开头', 0]
    elsif (m = line.match(/\A##\s*第\s*(\d+)\s*章/))
      current = ["第#{m[1]}章", 0]
    end
    sections << current if current
  elsif current
    spoken << line
    next unless line.match?(/\A(?:\d+[.、]|[-*])\s+\S/)

    current[1] += 1
    point_han_count += line.scan(/\p{Han}/).length
  end
end
section_names = sections.map(&:first)
errors << "讲稿卡的段落要依次是 开头、第1章、第2章、第3章；现在是 #{section_names.inspect}" unless section_names == %w[开头 第1章 第2章 第3章]
sections.each do |name, count|
  range = name == '开头' ? (4..7) : (4..10)
  errors << "讲稿卡「#{name}」没有要点（顶格写 `1.` 或 `-`）" if count.zero?
  warn "WARN: 讲稿卡「#{name}」有 #{count} 条要点，一般 #{range.min}–#{range.max} 条" if count.positive? && !range.cover?(count)
end
['**一句话反转**', '## 数字表', '## 别说', '## 录制'].each do |part|
  errors << "讲稿卡缺少 #{part}" unless card.include?(part)
end

scene_header = checklist[/^\|\s*#\s*\|\s*场景 id\s*\|.*$/]
if scene_header.nil?
  errors << 'publish checklist missing 分场景表（列：# | 场景 id | 起始要点 | 这段在讲什么 | 图 | 叠字 | 环境声）'
elsif !scene_header.include?('起始要点')
  errors << '分场景表第 3 列要是「起始要点」，填讲稿卡的要点 id（0.1、1.0、2.3）；口播稿行号的「起始句」已停用'
end

required_sections = [
  '## 推荐标题',
  '## 封面图片 Prompt',
  '## 标签',
  '## 发布文案',
  '## 发布时间',
  '## 背景音乐（Suno）',
  '## 画面与素材清单',
  '## 事实核对'
]
required_sections.each do |heading|
  errors << "publish checklist missing #{heading}" unless checklist.include?(heading)
end

errors << 'publish checklist must contain exactly 3 numbered recommended titles' unless checklist.scan(/^\d+\. \*\*/).length == 3

def han_count(text)
  text.scan(/\p{Han}/).length
end

def validate_title_length(errors, label, title)
  count = han_count(title)
  errors << "#{label} Chinese visible title has #{count} Han characters; maximum is 13" if count > 13
end

def normalize_title_key(text)
  text.to_s
      .sub(/\A\d+\s*\/\s*100\s*[｜|：:\-\s]*/, '')
      .gsub(/[\s\/\p{P}\p{S}]+/, '')
      .downcase
end

card_title = card.lines.first.to_s.sub(/^#\s*/, '').sub(/\s*[—–-]+\s*讲稿卡\s*\z/, '')
validate_title_length(errors, '讲稿卡 title', card_title)

checklist_title = checklist.lines.first.to_s.sub(/^#\s*/, '').sub(/\s+[—-]\s+发布清单\s*$/, '')
validate_title_length(errors, 'publish checklist title', checklist_title)

recommended_titles = checklist.scan(/^\d+\. \*\*(.+?)\*\*/).flatten
recommended_titles.each_with_index do |title, index|
  validate_title_length(errors, "recommended title #{index + 1}", title)
end

cover_title = checklist[/^封面标题：[ \t]*\r?\n(?:\r?\n)*[ \t]*`?([^`\r\n]+)`?[ \t]*$/, 1]
errors << 'cover title not found for title-length validation' unless cover_title
validate_title_length(errors, 'cover title', cover_title) if cover_title

if cover_title && !recommended_titles.empty?
  norm_cover = normalize_title_key(cover_title)
  norm_main = normalize_title_key(recommended_titles.first)
  if !norm_cover.empty? && !norm_main.empty? &&
     (norm_cover == norm_main || norm_main.include?(norm_cover) || norm_cover.include?(norm_main))
    warn "WARN: 封面字「#{cover_title}」和主推标题「#{recommended_titles.first}」重复或互为截短（请按封面 Skill 改成数字对比或判断句）"
  end
end

cover_fields = ['封面标题：', '备选标题：', '一句视觉方案：']
cover_fields.each do |field|
  errors << "cover prompt missing #{field}" unless checklist.include?(field)
end
errors << 'cover prompt missing Image2 一段式 Prompt：' unless checklist.match?(/Image2(?: \/ Image2\.5)? 一段式 Prompt：/)
errors << 'cover prompt missing COVER_DNA (v1 or v2)' unless checklist.match?(/COVER_DNA v[12]/)

suno_limits = [
  'strictly instrumental only',
  'no vocals',
  'no vocal chops',
  'no humming',
  'no choir',
  'no spoken word',
  'no whispers',
  'no ad-libs',
  'no vocal samples'
]
suno_limits.each do |limit|
  errors << "Suno prompt missing #{limit}" unless checklist.include?(limit)
end

forbidden_terms = %w[深度赋能 认知升级 底层逻辑 显著提升 抓手 高维度 不难发现 值得注意的是 在这个时代]
forbidden_hits = forbidden_terms.to_h { |term| [term, spoken.scan(term).length] }.reject { |_term, count| count.zero? }
errors << "forbidden AI-style terms found: #{forbidden_hits}" unless forbidden_hits.empty?

template_counts = ['不是', '而是', '真正', '你以为', '这就是', '很多人'].to_h do |phrase|
  [phrase, spoken.scan(phrase).length]
end

puts "card=#{card_files.first}"
puts "points=#{sections.map { |name, count| "#{name} #{count}" }.join(', ')}"
puts "point_han_count=#{point_han_count}"
puts format('estimated_minutes=%.1f（卡上约 200 字/分，AI03 实录）', point_han_count / 200.0)
puts "template_phrase_counts=#{template_counts}"

# “不是”是正常口语词，只在“不是……而是……”成串出现时才提醒
not_but = spoken.scan(/不是[^。\n]{0,20}而是/).length
warn format('WARN: 「不是…而是」出现 %d 次; 检查是否重复使用同一反转句式', not_but) if not_but > 3

# 发布文案：禁用 AI 腔和模板句（「这就是」「不是…而是」）只报 WARN，和讲稿卡的 FAIL 分开
copy_section = +''
in_copy = false
in_fence = false
checklist.each_line do |line|
  if line.match?(/\A\s*(?:```|~~~)/)
    in_fence = !in_fence
  elsif !in_fence && line.start_with?('## ')
    in_copy = line.strip.match?(/\A##\s+发布文案\z/)
    next
  end
  copy_section << line if in_copy
end
unless copy_section.empty?
  copy_forbidden = forbidden_terms.each_with_object({}) do |term, h|
    c = copy_section.scan(term).length
    h[term] = c if c.positive?
  end
  warn "WARN: 发布文案含禁用 AI 腔: #{copy_forbidden}" unless copy_forbidden.empty?

  copy_templates = {}
  copy_zhejiushi = copy_section.scan('这就是').length
  copy_templates['这就是'] = copy_zhejiushi if copy_zhejiushi.positive?
  copy_not_but = copy_section.scan(/不是[^。\n]{0,20}而是/).length
  copy_templates['不是…而是'] = copy_not_but if copy_not_but.positive?
  unless copy_templates.empty?
    warn "WARN: 发布文案含模板句: #{copy_templates}（抖音正文改用具体事实和问句收尾，避免概念盖章）"
  end
end

# 口吻浓度：基准是本人写的公众号稿三篇，标尺见 工具/video-script-creator/references/本人口吻-来自随记.md「九」
spoken_k = [point_han_count, 1].max / 1000.0
shi_per_k = (spoken.scan('其实').length / spoken_k).round(1)
warn format('WARN: 口吻「其实」每千字 %.1f 次（本人稿 4–7），改稀一点', shi_per_k) if shi_per_k > 8.5
drama_terms = %w[压根 拼命 昼夜 一清二楚 底牌 逼急 啃秃 冲到 偏偏 照得 一刀切]
drama_hits = drama_terms.each_with_object({}) { |term, h| c = spoken.scan(term).length; h[term] = c if c.positive? }
warn "WARN: 口吻「加戏词」本人稿里没有: #{drama_hits.keys.join(' ')}" unless drama_hits.empty?
num_heavy = []
spoken.each_line do |line|
  next unless line.match?(/\A(?:\d+[.、]|[-*])\s+\S/)
  body = line.sub(/\A(?:\d+[.、]|[-*])\s+/, '')
  count = body.scan(/\d+(?:\.\d+)?/).length
  num_heavy << "#{body.scan(/\p{Han}/).first(6).join}…#{count} 个" if count >= 5
end
warn "WARN: 口吻「一条要点数字过多」（≥5 个；本人稿一句最多两个，多的拆成缩进子条目）: #{num_heavy.join('，')}" unless num_heavy.empty?

# 句形：他的公众号稿冒号每千字 9.4、分号 4.1、一句 25 个汉字上下；卡上冒号一多，要点就成了「结论：证据」
spoken_body = spoken.lines.reject { |line| line.include?('栏目句照说') }.join
spoken_body_han = han_count(spoken_body)
if spoken_body_han.positive?
  [['冒号', '：', 12.0], ['分号', '；', 6.0]].each do |label, mark, cap|
    per_k = spoken_body.scan(mark).length * 1000.0 / spoken_body_han
    warn format('WARN: 句形「%s」每千字 %.1f 次（本人稿 %s），要点别写成「结论：证据」', label, per_k, label == '冒号' ? '9.4' : '4.1') if per_k > cap
  end
  sentences = spoken_body.split(/[。！？\n]/).map { |s| s.scan(/\p{Han}/).length }.reject(&:zero?)
  unless sentences.empty?
    avg = sentences.sum / sentences.length
    warn format('WARN: 句形 一句平均 %.0f 个汉字（本人稿 25 上下，上限 30），拆短一点', avg) if avg > 30
  end
end

# 骨架：卡上 `**骨架**：` 写 A–D，和相邻的两张卡不重样：同一系列的上一个序号，加另一条线最新的一期（写法见 工具/video-script-creator/SKILL.md「结构」）
# 12-08 之前的卡没有这一行，都是同一个走法，按 A 算
workspace_root = File.expand_path('..', __dir__)
other_cards = Dir.glob(File.join(workspace_root, '{已完成,进行中}', '*', '*-讲稿卡.md')).reject do |p|
  File.identical?(p, card_files.first.to_s) || p.include?('暂缓')
end
skeleton_line = ->(text) { text[/^\*\*骨架\*\*：\s*([A-D])/, 1] }
skeleton_of = ->(text) { skeleton_line.call(text) || 'A' }
# 目录名取系列和序号：AI时事08-… → ['AI', 8]，13-100-… → ['100', 13]
series_of = lambda do |path|
  name = File.basename(File.dirname(path))
  if (m = name.match(/\AAI时事(\d+)/)) then ['AI', m[1].to_i]
  elsif (m = name.match(/\A(\d+)-100/)) then ['100', m[1].to_i]
  end
end
if (mine = skeleton_line.call(card))
  if (own = series_of.call(card_files.first.to_s))
    ranked = other_cards.map { |p| [p, series_of.call(p)] }
    prev = ranked.select { |_p, s| s && s[0] == own[0] && s[1] < own[1] }.max_by { |_p, s| s[1] }
    other = ranked.select { |_p, s| s && s[0] != own[0] }.max_by { |_p, s| s[1] }
    neighbours = [prev, other].compact.map(&:first)
  else
    neighbours = other_cards.sort_by { |p| File.mtime(p) }.last(2)
  end
  same = neighbours.select { |p| skeleton_of.call(File.read(p, encoding: 'UTF-8')) == mine }
  unless same.empty?
    warn "WARN: 骨架「#{mine}」和相邻的卡重了: #{same.map { |p| File.basename(File.dirname(p))[/\A(?:AI时事\d+|\d+-100)/] || p }.join('、')}，换一个骨架；确实只合适这一个，交付时说明"
  end
elsif card.match?(/^\*\*骨架\*\*/)
  errors << '讲稿卡的「**骨架**：」后面要写 A / B / C / D'
else
  warn 'WARN: 讲稿卡没写「**骨架**：」（A–D，见 工具/video-script-creator/SKILL.md「结构」）'
end

# 复读：和别的卡共有的 7 个汉字以上的片段（括号里的舞台提示、栏目句不算）。原文引用可以留，其余的换成这期自己的说法
han_only = ->(s) { s.gsub(/（[^）]*）|\([^)]*\)/, '').gsub(/[^\p{Han}]/, '') }
def spoken_lines_of(text)
  out = []
  in_spoken = false
  text.each_line do |line|
    if line.start_with?('## ')
      in_spoken = line.match?(/\A##\s*(开头|第\s*\d+\s*章)/)
    elsif in_spoken && line.match?(/\A\s*(?:\d+[.、]|[-*])\s+\S/) && !line.include?('栏目句照说')
      out << yield(line)
    end
  end
  out
end
window = 7
seen = {}
other_cards.each do |p|
  label = File.basename(File.dirname(p))[/\A(?:AI时事\d+|\d+-100)/] || File.basename(File.dirname(p))
  spoken_lines_of(File.read(p, encoding: 'UTF-8')) { |l| han_only.call(l) }.each do |s|
    (s.length - window + 1).times { |i| (seen[s[i, window]] ||= []) << label }
  end
end
repeats = {}
spoken_lines_of(card) { |l| l }.each do |line|
  s = han_only.call(line)
  hit = Array.new(s.length, false)
  (s.length - window + 1).times { |i| window.times { |j| hit[i + j] = true } if seen.key?(s[i, window]) }
  i = 0
  while i < s.length
    unless hit[i]
      i += 1
      next
    end
    j = i
    j += 1 while j < s.length && hit[j]
    span = s[i...j]
    repeats[span] ||= seen[s[i, window]].uniq
    i = j
  end
end
unless repeats.empty?
  warn 'WARN: 复读 和别的卡相同的句子: ' + repeats.map { |span, eps| "#{span}（#{eps.first(3).join('、')}）" }.join('；')
end

if errors.empty?
  puts 'VALIDATION=PASS'
  exit 0
end

errors.each { |message| warn "FAIL: #{message}" }
puts 'VALIDATION=FAIL'
exit 1

/*
 * 大肥鱼桌宠（dsh-pet）挂件脚本 —— 纯静态前端，无 Live2D / 无后端通信。
 *
 * 出处：GitHub PC2005-cloud/dsh-pet（代码 MIT；动画素材仅限开源 / 非商业使用）。
 * 这里只做「网页挂件」这一层，不引入上游的 Electron / DSH 插件框架与 API。
 *
 * 渲染方式：两层 <img> 交叉淡入切换动作，素材是透明背景的 WebP 动图（8fps / 210×194），
 * 所以 Safari / iOS 上不会出现 WebM alpha 的黑底方块。
 *
 * 与 dsh-pet.html / dsh-pet.css 的契约：
 *   · 动作地址来自根节点的 data-anim-<键名> 属性（键名全小写，靠属性名读，不靠 dataset 驼峰）
 *   · 状态类：is-dragging / is-flying / is-flipped / is-sleeping / is-menu-open
 *     / is-collapsed / is-menu-below / is-picker-below / is-picker-left
 *   · 本脚本挂在 #pjax-container 之外，PJAX 切页不会重跑；data-ready 再兜一层防重复初始化。
 *
 * 动作表（GROUPS / LINES / DUR / NAMES）由 change/convert_all.py --emit 生成，别手改。
 */
(function () {
  'use strict';

  var root = document.getElementById('dsh-pet');
  if (!root || root.getAttribute('data-ready') === '1') return;
  root.setAttribute('data-ready', '1');

/* ===== 动作表开始：由 change/convert_all.py --emit 生成，勿手改 ===== */
  var GROUPS = {
    /* 点击回应 */
    click: [
      'dianji-kaixin', 'dianji-haixiu', 'dianji-shengqi', 'dianji-naoyang', 'dianji-huishou'
    ],
    /* 日常小动作 */
    daily: [
      'xiaqi-chenmian', 'haqian', 'shenlanyao', 'dakeshui-jingxing', 'beixia-yitiao', 'hengga',
      'yaoshan-naliang', 'zhaojingzi', 'qiaoji-zhuomian', 'xiadun-yasuo', 'xuanzhuan-zhanshi',
      'piaofu-tabu', 'chenjian-shuaya', 'qingkuai-jilu', 'huanzhuang-shise', 'weiba-paida',
      'tupaopao', 'pingkong-shenghua', 'hudie-huanrao', 'dongwu-huanrao', 'xiao-youling',
      'bian-gezi', 'tiaoyue-zhuasui', 'nvpu-liyi'
    ],
    /* 吃播（饭点会优先挑对应的一餐） */
    eat: [
      'chi-zaocan', 'chi-wucan', 'chi-wancan', 'chi-baifan', 'chi-wanfan', 'chi-fantuan',
      'chi-lingshi', 'touchi-beizhuazhu', 'chi-tangyuan', 'chi-jiaozi', 'chi-zongzi',
      'chi-niangao', 'chi-qingtuan', 'chi-tanghulu', 'chi-dazhaxie', 'chi-xigua',
      'chi-bingqilin', 'chi-labazhou', 'chi-chongyanggao', 'chi-changshoumian', 'shuan-huoguo',
      'chi-token', 'qidai-kaifan', 'chi-shenme'
    ],
    /* 玩耍 */
    play: [
      'sanqiu-paojie', 'wan-mofang', 'wan-qiche', 'puke-moshu', 'chou-tuoluo', 'ti-jianzi',
      'wan-shuiqiang', 'wan-youxi-qiji', 'xia-wuziqi', 'lu-mao', 'chui-qiqiu', 'chui-dizi',
      'tiqin-yanzou', 'keai-zhaiwu', 'yaobaiwu', 'nvpu-wu', 'wushi-tou', 'dangqiuqian',
      'qi-muma', 'zuozhuan-benpao', 'ceshen-jizaopao', 'kaixin-xiaopao', 'pangxie-zoulu',
      'lanjing-xianshi'
    ],
    /* 工作 / 写代码 */
    work: [
      'xie-daima', 'gongzuo-manglu', 'gongzuo-qingdian', 'gongzuo-sikao', 'gongzuo-tanqi',
      'gongzuo-duobu', 'gongzuo-qingzhu'
    ],
    /* 节日时令（按日期挑，不当季不出现） */
    festival: [
      'zhongqiu-yuebing', 'chazhuyu-shangju', 'chuanzhen-qiqiao', 'fang-yanhua',
      'fang-kongmingdeng', 'fang-hedeng', 'fang-fengzheng', 'shou-hongbao', 'xie-fuzi',
      'dui-xueren', 'shengdanshu', 'chai-liwu', 'nanguadeng', 'beiluoye-yanmo'
    ],
    /* 余额（纯装饰，不接后端） */
    balance: [
      'yue-jindai', 'yue-manyi', 'yue-ruchang', 'yue-shujin', 'yue-kongruxi', 'yue-busheng'
    ],
    /* 碎碎念 */
    mutter: [
      'mutter-cazhuo', 'mutter-fadai', 'mutter-duiping', 'mutter-shendu'
    ]
  };

  /* 动作 → 随机台词（没有台词的动作就只播动画、不冒泡） */
  var LINES = {
    'dianji-kaixin': ['嘿嘿，被你摸到啦~', '今天也要开心哦！', '摸摸头，收到啦'],
    'dianji-haixiu': ['诶…别、别一直看啦', '人、人家会害羞的…', '讨厌啦……'],
    'dianji-shengqi': ['哼，再戳我要生气了！', '不理你了啦！', '戳上瘾了是不是'],
    'dianji-naoyang': ['哈哈，好痒！', '别挠那里啦~', '咯咯咯……停、停一下'],
    'dianji-huishou': ['嗨~看这里！', '挥挥小手', '你好呀！'],
    'look': ['东张西望……', '那边好像有动静？', '我看看谁来了'],
    'sleep-in': ['好困……我先睡一会儿。', '那我去睡啦，晚安。', '撑不住了，眯一下……'],
    'sleep-out': ['唔……我醒了。', '睡饱啦！', '伸个懒腰，继续摸鱼'],
    'xiaqi-chenmian': ['让我眯一小会儿~', '呼……呼……'],
    'haqian': ['哈——欠——', '困得眼泪都出来了', '再打一个哈欠'],
    'shenlanyao': ['伸——个——懒——腰——', '久坐伤身啊', '胳膊都僵了'],
    'dakeshui-jingxing': ['啊！我没睡！', '谁、谁在叫我？', '刚才走神了一小会儿'],
    'beixia-yitiao': ['吓我一跳！', '别突然出现啦', '心都快跳出来了'],
    'hengga': ['哼～哼哼～', '今天心情不错', '这调子好听吗？'],
    'yaoshan-naliang': ['扇一扇，凉快多了', '这天气真热', '古风一下~'],
    'zhaojingzi': ['嗯，今天也很可爱', '照照镜子整理一下', '这发型还行吧？'],
    'qiaoji-zhuomian': ['哒、哒、哒', '敲敲桌子', '有点无聊……'],
    'xiadun-yasuo': ['蹲一下', '嘿嘿，扁了', '起来起来'],
    'xuanzhuan-zhanshi': ['转个圈~', '好看吗？', '展示一下新姿势'],
    'piaofu-tabu': ['踏踏踏……', '悬空走两步', '飘一会儿'],
    'chenjian-shuaya': ['刷牙刷牙~', '早起第一件事', '口气清新一整天'],
    'qingkuai-jilu': ['记一笔', '今天也要写点什么', '随手记一下'],
    'huanzhuang-shise': ['换身衣服试试', '这个颜色好看吗？', '试色试色'],
    'weiba-paida': ['拍拍拍', '尾巴有点痒', '啪！'],
    'tupaopao': ['咕噜咕噜~', '吐个泡泡玩玩', '噗——'],
    'pingkong-shenghua': ['变！', '送你一朵花', '魔法时间~'],
    'hudie-huanrao': ['头顶开花了', '有蝴蝶！', '香香的'],
    'dongwu-huanrao': ['好多小伙伴', '今天真热闹', '你们也来啦'],
    'xiao-youling': ['呜~', '不吓人的幽灵', '我飘起来了'],
    'bian-gezi': ['变！', '咕咕咕', '去哪了？'],
    'tiaoyue-zhuasui': ['抓到了！', '跳一下', '碎了……'],
    'nvpu-liyi': ['主人好~', '有礼啦', '欢迎回来'],
    'chi-zaocan': ['早饭吃饱饱', '今天吃什么好呢', '一天从早饭开始'],
    'chi-wucan': ['午饭时间！', '吃饱了才有力气', '吃点什么好'],
    'chi-wancan': ['晚饭吃点好的', '天黑了该吃饭了', '辛苦一天，开饭'],
    'chi-baifan': ['干饭干饭！', '这碗白饭真香~', '先吃一口再说'],
    'chi-wanfan': ['一口一口吃', '碗里的最香', '再来一碗？'],
    'chi-fantuan': ['饭团好吃！', '海苔脆脆的', '来一个吗？'],
    'chi-lingshi': ['咔嚓咔嚓', '零食停不下来', '这包归我了'],
    'touchi-beizhuazhu': ['我、我没偷吃！', '就一口……', '被抓到了'],
    'chi-tangyuan': ['元宵节快乐~', '芝麻馅的！', '好黏好黏'],
    'chi-jiaozi': ['饺子来啦', '蘸点醋', '这个有硬币？'],
    'chi-zongzi': ['粽叶好香', '咸的还是甜的？', '端午安康~'],
    'chi-niangao': ['黏黏的年糕', '步步高升~', '再来一块'],
    'chi-qingtuan': ['青团！', '艾草味儿的', '春天来了'],
    'chi-tanghulu': ['酸酸甜甜', '糖壳咬碎的声音', '好吃！'],
    'chi-dazhaxie': ['螃蟹！', '拆壳好费劲', '黄儿真香'],
    'chi-xigua': ['西瓜！', '一勺下去最爽', '夏天就是要吃这个'],
    'chi-bingqilin': ['好冰！', '化得好快', '甜~'],
    'chi-labazhou': ['暖乎乎的', '腊八了呀', '再来一碗'],
    'chi-chongyanggao': ['重阳糕', '层层叠叠真好看', '九月九~'],
    'chi-changshoumian': ['吸溜吸溜', '一根到底', '长长久久'],
    'shuan-huoguo': ['火锅！', '毛肚七上八下', '涮一片'],
    'chi-token': ['我吃 Token 长大', '算力真香', '再给点上下文'],
    'qidai-kaifan': ['开饭了吗？', '好香啊', '我等着呢'],
    'chi-shenme': ['今天吃什么？', '随便…不过要好吃', '你说呢'],
    'sanqiu-paojie': ['看我的！', '接住了', '哇哇哇'],
    'wan-mofang': ['这魔方有点难', '差一步就拼好了', '转、转、转……'],
    'wan-qiche': ['嘟嘟——', '小车跑起来', '嘀嘀'],
    'puke-moshu': ['看仔细了', '变！', '这张是你的牌吧'],
    'chou-tuoluo': ['转起来！', '啪！', '别停啊'],
    'ti-jianzi': ['一、二、三……', '毽子真好踢', '接住！'],
    'wan-shuiqiang': ['biu biu！', '别躲呀', '射程不错'],
    'wan-youxi-qiji': ['这关怎么过！', '不算不算，重来', '我手柄呢'],
    'xia-wuziqi': ['该你走了', '我这里要连五子了', '想好吃哪'],
    'lu-mao': ['呼噜呼噜~', '乖猫猫', '摸头杀'],
    'chui-qiqiu': ['呼——呼——', '鼓起来了', '砰！'],
    'chui-dizi': ['♪~', '听我吹一段', '这个音准吗'],
    'tiqin-yanzou': ['🎻', '拉一段给你听', '怎么有点跑调'],
    'keai-zhaiwu': ['一二三四', '跟着节奏', '跳得还行吧'],
    'yaobaiwu': ['摇摆摇摆', '♪~', '跟上节拍'],
    'nvpu-wu': ['转个身', '优雅~', '请多指教'],
    'wushi-tou': ['咚咚锵！', '新年好', '狮子来了'],
    'dangqiuqian': ['荡起来~', '再高一点', '风吹着真舒服'],
    'qi-muma': ['驾！', '木马转啊转', '再快一点'],
    'zuozhuan-benpao': ['跑起来！', '呼哧呼哧', '溜了溜了'],
    'ceshen-jizaopao': ['等等我！', '跑跑跑', '赶时间'],
    'kaixin-xiaopao': ['心情好~', '小跑两步', '哼着小曲跑'],
    'pangxie-zoulu': ['横着走~', '我是螃蟹', '小心夹你'],
    'lanjing-xianshi': ['吼——', '大鲸鱼来了', '别怕，我很温柔'],
    'xie-daima': ['写代码中……', '这个 bug 在哪呢', '编译通过了吗'],
    'gongzuo-manglu': ['忙着呢', '点、点、点', '手指要抽筋了'],
    'gongzuo-qingdian': ['归档一下', '整理整理', '都记好了'],
    'gongzuo-sikao': ['嗯……', '让我想想', '有思路了！'],
    'gongzuo-tanqi': ['唉……', '改不动了', '这需求……'],
    'gongzuo-duobu': ['走走想想', '等构建……', '怎么还没好'],
    'gongzuo-qingzhu': ['成了！', '终于跑通了！', '耶——'],
    'zhongqiu-yuebing': ['月亮好圆', '月饼要切四块', '中秋快乐~'],
    'chazhuyu-shangju': ['重阳登高', '菊花开了', '茱萸插好了'],
    'chuanzhen-qiqiao': ['七夕快乐~', '穿进去了！', '手要稳'],
    'fang-yanhua': ['砰！啪！', '好漂亮', '新年快乐'],
    'fang-kongmingdeng': ['许个愿', '飞起来了', '灯飘远了'],
    'fang-hedeng': ['河灯顺水漂', '愿一切都好', '轻轻放下去'],
    'fang-fengzheng': ['线再放长点', '风筝飞得真高', '抓好线'],
    'shou-hongbao': ['谢谢！', '红包拿来~', '恭喜发财'],
    'xie-fuzi': ['写个福字', '福到啦', '横平竖直'],
    'dui-xueren': ['雪人成型了', '给它安个鼻子', '好冷好冷'],
    'shengdanshu': ['挂个彩球', '圣诞快乐~', '树顶放星星'],
    'chai-liwu': ['会是什么呢？', '拆开看看', '哇！'],
    'nanguadeng': ['不给糖就捣蛋', '南瓜灯亮了', '万圣节快乐'],
    'beiluoye-yanmo': ['秋天来了', '叶子好多', '救命……'],
    'yue-jindai': ['钱袋鼓鼓的', '叮当响', '最近还不错'],
    'yue-manyi': ['满出来了！', '发财了发财了', '数都数不完'],
    'yue-ruchang': ['还行吧', '够用就好', '平平淡淡'],
    'yue-shujin': ['怎么这么少', '再数一遍', '哎……'],
    'yue-kongruxi': ['空空如也', '下个月再说', '省着点花'],
    'yue-busheng': ['一分都没了', '真的一分都没了', '靠你了'],
    'mutter-cazhuo': ['桌子有点灰，擦一擦', '收拾干净心情就好', '顺手擦一下嘛'],
    'mutter-fadai': ['发呆中，勿扰……', '嗯？我刚才在想什么来着', '脑子空空，也挺好'],
    'mutter-duiping': ['盯着屏幕发呆……', '这篇写完了吗？还没吧', '看累了就休息一会儿哦'],
    'mutter-shendu': ['让我想想……', '好像有思路了', '不对，再想一遍']
  };

  /* 每条动作的实际时长（ms）：上游有几条只有 5 秒，不能一律按 10 秒算 */
  var DUR = {
    'idle': 10000,
    'dianji-kaixin': 10000,
    'dianji-haixiu': 10000,
    'dianji-shengqi': 10000,
    'dianji-naoyang': 10000,
    'dianji-huishou': 10000,
    'look': 10000,
    'drag': 10000,
    'sleep-in': 10000,
    'sleep-loop': 10000,
    'sleep-out': 10000,
    'xiaqi-chenmian': 10000,
    'haqian': 10000,
    'shenlanyao': 10000,
    'dakeshui-jingxing': 10000,
    'beixia-yitiao': 10000,
    'hengga': 10000,
    'yaoshan-naliang': 10000,
    'zhaojingzi': 10000,
    'qiaoji-zhuomian': 10000,
    'xiadun-yasuo': 10000,
    'xuanzhuan-zhanshi': 10000,
    'piaofu-tabu': 10000,
    'chenjian-shuaya': 10000,
    'qingkuai-jilu': 10000,
    'huanzhuang-shise': 10000,
    'weiba-paida': 10000,
    'tupaopao': 10000,
    'pingkong-shenghua': 10000,
    'hudie-huanrao': 10000,
    'dongwu-huanrao': 10000,
    'xiao-youling': 10000,
    'bian-gezi': 10000,
    'tiaoyue-zhuasui': 10000,
    'nvpu-liyi': 10000,
    'chi-zaocan': 10000,
    'chi-wucan': 10000,
    'chi-wancan': 10000,
    'chi-baifan': 10000,
    'chi-wanfan': 5125,
    'chi-fantuan': 5125,
    'chi-lingshi': 10000,
    'touchi-beizhuazhu': 10000,
    'chi-tangyuan': 10000,
    'chi-jiaozi': 10000,
    'chi-zongzi': 10000,
    'chi-niangao': 10000,
    'chi-qingtuan': 10000,
    'chi-tanghulu': 10000,
    'chi-dazhaxie': 10000,
    'chi-xigua': 10000,
    'chi-bingqilin': 10000,
    'chi-labazhou': 10000,
    'chi-chongyanggao': 10000,
    'chi-changshoumian': 10000,
    'shuan-huoguo': 10000,
    'chi-token': 10000,
    'qidai-kaifan': 5125,
    'chi-shenme': 10000,
    'sanqiu-paojie': 10000,
    'wan-mofang': 10000,
    'wan-qiche': 10000,
    'puke-moshu': 10000,
    'chou-tuoluo': 10000,
    'ti-jianzi': 10000,
    'wan-shuiqiang': 10000,
    'wan-youxi-qiji': 10000,
    'xia-wuziqi': 10000,
    'lu-mao': 10000,
    'chui-qiqiu': 10000,
    'chui-dizi': 10000,
    'tiqin-yanzou': 10000,
    'keai-zhaiwu': 10000,
    'yaobaiwu': 10000,
    'nvpu-wu': 10000,
    'wushi-tou': 10000,
    'dangqiuqian': 10000,
    'qi-muma': 10000,
    'zuozhuan-benpao': 10000,
    'ceshen-jizaopao': 10000,
    'kaixin-xiaopao': 10000,
    'pangxie-zoulu': 10000,
    'lanjing-xianshi': 10000,
    'xie-daima': 10000,
    'gongzuo-manglu': 10000,
    'gongzuo-qingdian': 10000,
    'gongzuo-sikao': 10000,
    'gongzuo-tanqi': 4875,
    'gongzuo-duobu': 10000,
    'gongzuo-qingzhu': 10000,
    'zhongqiu-yuebing': 10000,
    'chazhuyu-shangju': 10000,
    'chuanzhen-qiqiao': 10000,
    'fang-yanhua': 10000,
    'fang-kongmingdeng': 10000,
    'fang-hedeng': 10000,
    'fang-fengzheng': 10000,
    'shou-hongbao': 10000,
    'xie-fuzi': 10000,
    'dui-xueren': 10000,
    'shengdanshu': 10000,
    'chai-liwu': 10000,
    'nanguadeng': 10000,
    'beiluoye-yanmo': 10000,
    'yue-jindai': 10000,
    'yue-manyi': 10000,
    'yue-ruchang': 10000,
    'yue-shujin': 10000,
    'yue-kongruxi': 10000,
    'yue-busheng': 10000,
    'mutter-cazhuo': 10000,
    'mutter-fadai': 10000,
    'mutter-duiping': 10000,
    'mutter-shendu': 10000
  };

  /* 动作 → 中文名（「选动作」面板里显示用） */
  var NAMES = {
    'idle': '待机呼吸休闲',
    'dianji-kaixin': '点击回应-开心跃动',
    'dianji-haixiu': '点击回应-害羞惊讶',
    'dianji-shengqi': '点击回应-傲娇生气',
    'dianji-naoyang': '点击回应-挠痒咯咯笑',
    'dianji-huishou': '点击回应-元气挥手',
    'look': '东张西望',
    'drag': '被鼠标拖拽悬空反馈',
    'sleep-in': '睡觉-开始',
    'sleep-loop': '睡觉-循环',
    'sleep-out': '睡觉-起来',
    'xiaqi-chenmian': '原地小憩沉眠',
    'haqian': '哈欠连天',
    'shenlanyao': '超大伸懒腰',
    'dakeshui-jingxing': '打瞌睡被惊醒',
    'beixia-yitiao': '被吓一跳',
    'hengga': '悠闲哼歌',
    'yaoshan-naliang': '摇扇纳凉',
    'zhaojingzi': '照镜子',
    'qiaoji-zhuomian': '原地敲击桌面互动',
    'xiadun-yasuo': '原地重力下蹲压缩',
    'xuanzhuan-zhanshi': '小幅度原地360度旋转展示',
    'piaofu-tabu': '原地漂浮踏步',
    'chenjian-shuaya': '晨间刷牙',
    'qingkuai-jilu': '轻快记录',
    'huanzhuang-shise': '整体换装试色',
    'weiba-paida': '用鲸鱼尾巴拍打地面',
    'tupaopao': '鲸鱼吐泡泡特效',
    'pingkong-shenghua': '凭空生花',
    'hudie-huanrao': '蝴蝶蜜蜂环绕头顶开花',
    'dongwu-huanrao': '动物环绕',
    'xiao-youling': '萌化小幽灵',
    'bian-gezi': '变鸽子',
    'tiaoyue-zhuasui': '原地跳跃抓碎头顶物品',
    'nvpu-liyi': '女仆屈膝礼仪',
    'chi-zaocan': '吃早餐',
    'chi-wucan': '吃午餐',
    'chi-wancan': '吃晚餐',
    'chi-baifan': '吃白饭',
    'chi-wanfan': '吃饭·碗饭',
    'chi-fantuan': '吃饭团',
    'chi-lingshi': '大口吃零食',
    'touchi-beizhuazhu': '偷吃零食被抓住',
    'chi-tangyuan': '吃汤圆',
    'chi-jiaozi': '吃饺子',
    'chi-zongzi': '吃粽子',
    'chi-niangao': '吃年糕',
    'chi-qingtuan': '吃青团',
    'chi-tanghulu': '吃糖葫芦',
    'chi-dazhaxie': '吃大闸蟹',
    'chi-xigua': '吃西瓜',
    'chi-bingqilin': '吃冰淇淋融化',
    'chi-labazhou': '吃腊八粥',
    'chi-chongyanggao': '吃重阳糕',
    'chi-changshoumian': '吃长寿面',
    'shuan-huoguo': '涮火锅',
    'chi-token': '吃Token',
    'qidai-kaifan': '期待开饭',
    'chi-shenme': '是啊，吃什么',
    'sanqiu-paojie': '三球抛接',
    'wan-mofang': '原地专心玩魔方',
    'wan-qiche': '原地蹲下玩玩具汽车',
    'puke-moshu': '扑克魔术',
    'chou-tuoluo': '抽陀螺',
    'ti-jianzi': '踢毽子',
    'wan-shuiqiang': '玩水枪',
    'wan-youxi-qiji': '玩游戏气急败坏',
    'xia-wuziqi': '下五子棋',
    'lu-mao': '撸猫',
    'chui-qiqiu': '吹气球',
    'chui-dizi': '吹笛子',
    'tiqin-yanzou': '小提琴演奏',
    'keai-zhaiwu': '可爱宅舞',
    'yaobaiwu': '轻快摇摆舞',
    'nvpu-wu': '优雅女仆舞',
    'wushi-tou': '舞狮头',
    'dangqiuqian': '荡秋千',
    'qi-muma': '骑木马',
    'zuozhuan-benpao': '原地左转奔跑',
    'ceshen-jizaopao': '侧身急躁跑',
    'kaixin-xiaopao': '开心小跑',
    'pangxie-zoulu': '螃蟹走路',
    'lanjing-xianshi': '蓝鲸现世',
    'xie-daima': '写代码',
    'gongzuo-manglu': '工作状态-忙碌点按',
    'gongzuo-qingdian': '工作状态-清点归档',
    'gongzuo-sikao': '工作状态-思考冒泡',
    'gongzuo-tanqi': '工作状态-垂头叹气冒汗',
    'gongzuo-duobu': '工作状态-原地踱步张望',
    'gongzuo-qingzhu': '工作状态-雀跃庆祝',
    'zhongqiu-yuebing': '中秋赏月吃月饼',
    'chazhuyu-shangju': '插茱萸赏菊',
    'chuanzhen-qiqiao': '穿针乞巧',
    'fang-yanhua': '放烟花',
    'fang-kongmingdeng': '放孔明灯',
    'fang-hedeng': '放河灯',
    'fang-fengzheng': '放风筝',
    'shou-hongbao': '收红包',
    'xie-fuzi': '写福字',
    'dui-xueren': '堆雪人',
    'shengdanshu': '装点圣诞树',
    'chai-liwu': '拆礼物',
    'nanguadeng': '讨糖南瓜灯',
    'beiluoye-yanmo': '被落叶淹没',
    'yue-jindai': '余额-金袋叮当',
    'yue-manyi': '余额-钱袋满溢',
    'yue-ruchang': '余额-钱袋如常',
    'yue-shujin': '余额-数金皱眉',
    'yue-kongruxi': '余额-袋空如洗',
    'yue-busheng': '余额-分文不剩',
    'mutter-cazhuo': '碎碎念-擦桌碎碎念',
    'mutter-fadai': '碎碎念-发呆碎碎念',
    'mutter-duiping': '碎碎念-对屏碎碎念',
    'mutter-shendu': '深度思考碎碎念'
  };
/* ===== 动作表结束 ===== */

  /* 节日表：MM-DD → 动作键。农历节日按「常见公历近似日」放，宁可早一天也别整年不出现 */
  var FESTIVALS = {
    '01-01': 'fang-yanhua',
    '05-05': 'chi-zongzi',
    '06-01': 'chui-qiqiu',
    '07-07': 'chuanzhen-qiqiao',
    '08-15': 'zhongqiu-yuebing',
    '09-09': 'chi-chongyanggao',
    '10-01': 'fang-yanhua',
    '12-08': 'chi-labazhou',
    '12-25': 'shengdanshu'
  };

  /* 睡觉时的碎碎念（没有台词的动作只播动画不冒泡） */
  var SLEEP_LINES = ['呼……呼……', '睡着了也在摸鱼', 'zzz……', '梦里全是 token'];

  /* 「选动作」面板里的分组标题，顺序跟 GROUPS 的键顺序一致 */
  var GROUP_NAMES = {
    click: '点击回应',
    daily: '日常小动作',
    eat: '吃播',
    play: '玩耍',
    work: '工作 / 写代码',
    festival: '节日时令',
    balance: '余额',
    mutter: '碎碎念'
  };

  var IDLE = 'idle';
  var STORE = 'dsh-pet:v1';
  var GRAVITY = 2600;   // px/s²
  var BOUNCE = 0.42;
  var FRICTION = 0.86;

  var stack = root.querySelector('.dsh-pet__stack');
  var frames = [
    root.querySelector('.dsh-pet__frame--front'),
    root.querySelector('.dsh-pet__frame--back')
  ];
  var bubble = root.querySelector('.dsh-pet__bubble');
  var menu = root.querySelector('.dsh-pet__menu');
  var picker = root.querySelector('.dsh-pet__picker');
  var pickerList = root.querySelector('.dsh-pet__picker-list');
  var pickerSearch = root.querySelector('.dsh-pet__picker-search');
  var toggleBtn = root.querySelector('.dsh-pet__toggle');
  var restoreBtn = root.querySelector('.dsh-pet__restore');
  var soundBtn = menu && menu.querySelector('[data-pet-act="sound"]');
  var festivalBtn = menu && menu.querySelector('[data-pet-act="festival"]');

  if (!stack || !frames[0] || !frames[1] || !menu) return;

  var poster = root.getAttribute('data-poster') || '';
  var mediaDir = poster.replace(/[^/]*$/, '');   // '…/media/idle.png' → '…/media/'

  var activeIdx = 0;          // 当前可见的是 frames[activeIdx]
  var frameSrc = ['', ''];
  var paintToken = 0;
  var animTimer = 0;
  var sleepTimer = 0;
  var bubbleTimer = 0;
  var idleTimer = 0;
  var sleeping = false;
  var soundOn = true;
  var audio = null;
  var drag = null;

  /* ---------- 小工具 ---------- */
  function pick(list) {
    if (!list || !list.length) return '';
    return list[Math.floor(Math.random() * list.length)];
  }

  function pad2(n) {
    return (n < 10 ? '0' : '') + n;
  }

  function animSrc(name) {
    if (!name) return '';
    return root.getAttribute('data-anim-' + name) || (mediaDir ? mediaDir + name + '.webp' : '');
  }

  function gapBottom() {
    var v = parseFloat(getComputedStyle(root).getPropertyValue('--dsh-pet-gap-bottom'));
    return isNaN(v) ? 14 : v;
  }

  /* ---------- 台词气泡 ---------- */
  function say(text, ms) {
    if (!bubble) return;
    clearTimeout(bubbleTimer);
    if (!text) {
      bubble.classList.remove('is-visible');
      return;
    }
    bubble.textContent = text;
    bubble.classList.add('is-visible');
    bubbleTimer = setTimeout(function () {
      bubble.classList.remove('is-visible');
    }, ms || 2400);
  }

  /* ---------- 音效 ---------- */
  function quack() {
    if (!soundOn) return;
    var url = root.getAttribute('data-sound');
    if (!url) return;
    try {
      if (!audio) {
        audio = new Audio(url);
        audio.preload = 'auto';
      }
      audio.currentTime = 0;
      var p = audio.play();
      if (p && p.catch) p.catch(function () {});
    } catch (e) { /* 自动播放被拦就静默 */ }
  }

  function setSound(on) {
    soundOn = !!on;
    if (soundBtn) soundBtn.textContent = soundOn ? '音效：开' : '音效：关';
    save();
  }

  /* ---------- 动作播放：两层 img 交叉淡入 ---------- */
  function paint(name) {
    var url = animSrc(name);
    if (!url) return;
    var hi = 1 - activeIdx;
    var img = frames[hi];
    var token = ++paintToken;

    function swap() {
      if (token !== paintToken) return;
      img.classList.add('is-active');
      frames[activeIdx].classList.remove('is-active');
      activeIdx = hi;
    }

    if (frameSrc[hi] === url && img.complete && img.naturalWidth) {
      swap();
      return;
    }

    frameSrc[hi] = url;
    img.onload = function () {
      img.onload = null;
      swap();
    };
    img.src = url;
    // 缓存命中时 onload 可能已经错过，补一次检查
    if (img.complete && img.naturalWidth) {
      img.onload = null;
      swap();
    }
  }

  // 播放一个动作：dur 到点后回到 idle。line 传字符串可覆盖随机台词，传 '' 则不冒泡。
  function play(name, line) {
    if (!name || !animSrc(name)) return;
    clearTimeout(animTimer);
    clearTimeout(sleepTimer);
    if (sleeping && name !== 'sleep-out') {
      sleeping = false;
      root.classList.remove('is-sleeping');
    }

    var dur = DUR[name] || 2400;
    paint(name);

    var text = line === undefined ? pick(LINES[name]) : line;
    if (text) say(text, Math.max(1800, dur + 900));

    animTimer = setTimeout(function () {
      paint(IDLE);
    }, dur);
  }

  function groupAct(group, line) {
    var pool = GROUPS[group];
    if (!pool || !pool.length) pool = GROUPS.daily;
    var name = pick(pool);
    if (name) play(name, line);
  }

  /* ---------- 睡觉 ---------- */
  function goSleep() {
    if (sleeping) return;
    sleeping = true;
    clearTimeout(animTimer);
    root.classList.add('is-sleeping');
    paint('sleep-in');
    say(pick(SLEEP_LINES), 3200);
    sleepTimer = setTimeout(function () {
      paint('sleep-loop');
    }, DUR['sleep-in'] || 2000);
  }

  function wakeUp() {
    if (!sleeping) return;
    sleeping = false;
    clearTimeout(sleepTimer);
    root.classList.remove('is-sleeping');
    paint('sleep-out');
    say(pick(LINES['sleep-out']) || '唔……我醒了。', 2600);
    sleepTimer = setTimeout(function () {
      paint(IDLE);
    }, DUR['sleep-out'] || 2000);
  }

  /* ---------- 节日 ---------- */
  function festivalSlug() {
    var d = new Date();
    return FESTIVALS[pad2(d.getMonth() + 1) + '-' + pad2(d.getDate())] || '';
  }

  /* ---------- 定位 / 拖拽 / 抛掷 ---------- */
  function place(x, y) {
    root.style.right = 'auto';
    root.style.bottom = 'auto';
    root.style.left = Math.round(x) + 'px';
    root.style.top = Math.round(y) + 'px';
  }

  function isPlaced() {
    return !!root.style.left;
  }

  function clampToViewport() {
    if (!isPlaced()) return;
    var box = root.getBoundingClientRect();
    var x = Math.min(Math.max(box.left, 0), Math.max(window.innerWidth - box.width, 0));
    var y = Math.min(Math.max(box.top, 0), Math.max(window.innerHeight - box.height, 0));
    place(x, y);
  }

  function flip(on) {
    root.classList.toggle('is-flipped', !!on);
  }

  function fly(vx, vy) {
    var box = root.getBoundingClientRect();
    var x = box.left;
    var y = box.top;
    var w = box.width;
    var h = box.height;
    var raf = 0;
    var last = 0;

    root.classList.add('is-flying');
    flip(vx < 0);

    function stop(px, py) {
      cancelAnimationFrame(raf);
      root.classList.remove('is-flying');
      place(px, py);
      save();
    }

    function frame(now) {
      if (!last) last = now;
      var dt = Math.min((now - last) / 1000, 0.05);
      last = now;

      vy += GRAVITY * dt;
      x += vx * dt;
      y += vy * dt;

      var maxX = Math.max(window.innerWidth - w, 0);
      if (x < 0) {
        x = 0;
        vx = -vx * BOUNCE;
        flip(vx > 0);
      } else if (x > maxX) {
        x = maxX;
        vx = -vx * BOUNCE;
        flip(vx < 0);
      }

      var floorY = Math.max(window.innerHeight - h - gapBottom(), 0);
      if (y >= floorY) {
        y = floorY;
        vy = -vy * BOUNCE;
        vx *= FRICTION;
        if (Math.abs(vy) < 150) {
          stop(x, y);
          return;
        }
      }

      place(x, y);
      raf = requestAnimationFrame(frame);
    }

    raf = requestAnimationFrame(frame);
  }

  function limitV(v) {
    var max = 1900;
    return Math.max(-max, Math.min(max, v || 0));
  }

  function onDown(e) {
    if (e.button !== undefined && e.button !== 0) return;   // 右键留给 contextmenu
    if (root.classList.contains('is-collapsed')) return;

    closeMenu();
    closePicker();

    var box = root.getBoundingClientRect();
    drag = {
      id: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      left: box.left,
      top: box.top,
      lastX: e.clientX,
      lastY: e.clientY,
      lastT: (window.performance && performance.now()) || Date.now(),
      vx: 0,
      vy: 0,
      moved: false,
      suppressed: false,
      longTimer: 0
    };

    // 触屏长按出菜单（鼠标用右键）
    drag.longTimer = setTimeout(function () {
      if (!drag || drag.moved) return;
      drag.suppressed = true;
      openMenu();
    }, 520);

    try { stack.setPointerCapture(e.pointerId); } catch (err) {}
    stack.addEventListener('pointermove', onMove);
    stack.addEventListener('pointerup', onUp);
    stack.addEventListener('pointercancel', onUp);
  }

  function onMove(e) {
    if (!drag || e.pointerId !== drag.id) return;

    var dx = e.clientX - drag.startX;
    var dy = e.clientY - drag.startY;

    if (!drag.moved && Math.abs(dx) + Math.abs(dy) > 6) {
      drag.moved = true;
      clearTimeout(drag.longTimer);
      root.classList.add('is-dragging');
      if (sleeping) wakeUp();
      place(drag.left, drag.top);   // 从 right/bottom 定位切成 left/top
    }

    if (!drag.moved) return;

    var now = (window.performance && performance.now()) || Date.now();
    var dt = (now - drag.lastT) / 1000;
    if (dt > 0.001) {
      drag.vx = (e.clientX - drag.lastX) / dt;
      drag.vy = (e.clientY - drag.lastY) / dt;
    }
    drag.lastX = e.clientX;
    drag.lastY = e.clientY;
    drag.lastT = now;

    place(drag.left + dx, drag.top + dy);
    if (Math.abs(dx) > 10) flip(dx < 0);
  }

  function onUp(e) {
    if (!drag || e.pointerId !== drag.id) return;

    var d = drag;
    drag = null;
    clearTimeout(d.longTimer);
    try { stack.releasePointerCapture(e.pointerId); } catch (err) {}
    stack.removeEventListener('pointermove', onMove);
    stack.removeEventListener('pointerup', onUp);
    stack.removeEventListener('pointercancel', onUp);

    if (d.moved) {
      root.classList.remove('is-dragging');
      fly(limitV(d.vx), limitV(d.vy));
      return;
    }

    if (d.suppressed) return;   // 长按刚弹过菜单，别再当成点击

    quack();
    if (sleeping) {
      wakeUp();
      return;
    }
    play(pick(GROUPS.click) || 'dianji-kaixin');
  }

  /* ---------- 菜单 ---------- */
  function openMenu() {
    if (root.classList.contains('is-collapsed')) return;
    closePicker();
    menu.hidden = false;
    root.classList.add('is-menu-open');
    if (festivalBtn) festivalBtn.hidden = !festivalSlug();

    var box = root.getBoundingClientRect();
    root.classList.toggle('is-menu-below', box.top < menu.offsetHeight + 24);
  }

  function closeMenu() {
    if (!menu) return;
    menu.hidden = true;
    root.classList.remove('is-menu-open');
  }

  function act(name) {
    switch (name) {
      case 'pat':
        play(pick(GROUPS.click) || 'dianji-kaixin');
        break;
      case 'pick':
        openPicker();
        return;
      case 'eat':
        groupAct('eat');
        break;
      case 'play':
        groupAct('play');
        break;
      case 'work':
        groupAct('work');
        break;
      case 'mutter':
        groupAct('mutter');
        break;
      case 'festival':
        play(festivalSlug() || pick(GROUPS.festival));
        break;
      case 'balance':
        play('keai-zhaiwu', '余额查不动啦，先欠着~');
        break;
      case 'sleep':
        goSleep();
        break;
      case 'sound':
        setSound(!soundOn);
        quack();
        break;
      case 'reset':
        root.style.left = '';
        root.style.top = '';
        root.style.right = '';
        root.style.bottom = '';
        flip(false);
        save();
        say('回到老位置～', 1600);
        break;
      case 'collapse':
        collapse();
        break;
      default:
        break;
    }
    closeMenu();
  }

  if (menu) {
    menu.addEventListener('click', function (e) {
      var btn = e.target.closest ? e.target.closest('[data-pet-act]') : null;
      if (btn) act(btn.getAttribute('data-pet-act'));
    });
  }

  /* ---------- 选动作面板 ---------- */
  function buildPicker() {
    if (!pickerList) return;
    var frag = document.createDocumentFragment();

    Object.keys(GROUPS).forEach(function (group) {
      var items = GROUPS[group];
      if (!items || !items.length) return;
      var box = document.createElement('div');
      box.className = 'dsh-pet__picker-group';
      box.setAttribute('data-group', group);

      var title = document.createElement('p');
      title.className = 'dsh-pet__picker-title';
      title.textContent = GROUP_NAMES[group] || group;
      box.appendChild(title);

      items.forEach(function (slug) {
        var b = document.createElement('button');
        b.type = 'button';
        b.setAttribute('data-pet-anim', slug);
        b.textContent = NAMES[slug] || slug;
        box.appendChild(b);
      });

      frag.appendChild(box);
    });

    var empty = document.createElement('p');
    empty.className = 'dsh-pet__picker-empty';
    empty.textContent = '没有匹配的动作';
    empty.hidden = true;
    frag.appendChild(empty);

    pickerList.textContent = '';
    pickerList.appendChild(frag);
  }

  function filterPicker(q) {
    if (!pickerList) return;
    q = (q || '').trim().toLowerCase();
    var groups = pickerList.querySelectorAll('.dsh-pet__picker-group');
    var total = 0;

    Array.prototype.forEach.call(groups, function (box) {
      var shown = 0;
      Array.prototype.forEach.call(box.querySelectorAll('button'), function (b) {
        var slug = b.getAttribute('data-pet-anim') || '';
        var hit = !q || slug.indexOf(q) > -1 || b.textContent.toLowerCase().indexOf(q) > -1;
        b.hidden = !hit;
        if (hit) shown++;
      });
      box.hidden = !shown;
      total += shown;
    });

    var empty = pickerList.querySelector('.dsh-pet__picker-empty');
    if (empty) empty.hidden = total > 0;
  }

  function openPicker() {
    if (!picker) return;
    closeMenu();
    if (!pickerList || !pickerList.querySelector('.dsh-pet__picker-group')) buildPicker();

    picker.hidden = false;
    root.classList.add('is-menu-open');

    var box = root.getBoundingClientRect();
    root.classList.toggle('is-picker-below', box.top < 360);
    root.classList.toggle('is-picker-left', box.right - 208 < 8);

    if (pickerSearch) {
      pickerSearch.value = '';
      filterPicker('');
      try { pickerSearch.focus({ preventScroll: true }); } catch (err) { pickerSearch.focus(); }
    }
  }

  function closePicker() {
    if (!picker) return;
    picker.hidden = true;
    root.classList.remove('is-picker-below', 'is-picker-left');
    if (menu && menu.hidden) root.classList.remove('is-menu-open');
  }

  if (pickerList) {
    pickerList.addEventListener('click', function (e) {
      var btn = e.target.closest ? e.target.closest('[data-pet-anim]') : null;
      if (!btn) return;
      closePicker();
      play(btn.getAttribute('data-pet-anim'));
    });
  }

  if (pickerSearch) {
    pickerSearch.addEventListener('input', function () {
      filterPicker(pickerSearch.value);
    });
  }

  /* ---------- 折叠 ---------- */
  function collapse() {
    closeMenu();
    closePicker();
    root.classList.add('is-collapsed');
    if (toggleBtn) toggleBtn.setAttribute('aria-expanded', 'false');
    say('', 0);
    save();
  }

  function expand() {
    root.classList.remove('is-collapsed');
    if (toggleBtn) toggleBtn.setAttribute('aria-expanded', 'true');
    save();
  }

  if (toggleBtn) {
    toggleBtn.addEventListener('click', function (e) {
      e.stopPropagation();
      if (root.classList.contains('is-collapsed')) expand();
      else collapse();
    });
  }

  if (restoreBtn) {
    restoreBtn.addEventListener('click', function (e) {
      e.stopPropagation();
      expand();
      quack();
      say('我回来啦！', 1600);
    });
  }

  /* ---------- 持久化 ---------- */
  function save() {
    try {
      var x = parseFloat(root.style.left);
      var y = parseFloat(root.style.top);
      localStorage.setItem(STORE, JSON.stringify({
        x: isNaN(x) ? null : x,
        y: isNaN(y) ? null : y,
        collapsed: root.classList.contains('is-collapsed'),
        flipped: root.classList.contains('is-flipped'),
        sound: soundOn
      }));
    } catch (e) { /* 隐私模式下 localStorage 可能不可用 */ }
  }

  function load() {
    var raw = null;
    try { raw = localStorage.getItem(STORE); } catch (e) { return; }
    if (!raw) return;
    var s = null;
    try { s = JSON.parse(raw); } catch (e) { return; }
    if (!s || typeof s !== 'object') return;

    soundOn = s.sound !== false;
    if (soundBtn) soundBtn.textContent = soundOn ? '音效：开' : '音效：关';

    if (s.collapsed) {
      root.classList.add('is-collapsed');
      if (toggleBtn) toggleBtn.setAttribute('aria-expanded', 'false');
    }
    if (typeof s.x === 'number' && typeof s.y === 'number') place(s.x, s.y);
    if (s.flipped) flip(true);
  }

  /* ---------- 闲置时自己动一动 ---------- */
  function scheduleIdleAct() {
    clearTimeout(idleTimer);
    idleTimer = setTimeout(function () {
      var busy = drag || sleeping || root.classList.contains('is-collapsed') ||
        root.classList.contains('is-flying') || !menu.hidden || (picker && !picker.hidden);

      if (!busy && !document.hidden) {
        if (Math.random() < 0.62) {
          groupAct('daily');
        } else if (Math.random() < 0.6) {
          play('look', '');
          flip(Math.random() < 0.5);
        }
      }
      scheduleIdleAct();
    }, 24000 + Math.random() * 26000);
  }

  /* ---------- 事件绑定 ---------- */
  stack.addEventListener('pointerdown', onDown);
  stack.addEventListener('contextmenu', function (e) {
    e.preventDefault();
    openMenu();
  });

  document.addEventListener('pointerdown', function (e) {
    if (root.contains(e.target)) return;
    closeMenu();
    closePicker();
  }, true);

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' || e.key === 'Esc') {
      closeMenu();
      closePicker();
    }
  });

  window.addEventListener('resize', clampToViewport);

  /* ---------- 启动 ---------- */
  load();
  paint(IDLE);
  scheduleIdleAct();
})();
